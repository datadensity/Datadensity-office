"""Expenses (plan §4.4): recording, categorising, lifecycle, duplicates, history."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import AfterValidator, Field

from app.core.errors import ConflictError, PermissionDeniedError
from app.finance.categories import EXPENSE_CATEGORIES
from app.finance.currency import require_currency
from app.finance.lifecycle import (
    EXPENSE_TRANSITIONS,
    ExpenseAction,
    InvalidTransition,
    require_draft,
    transition,
)
from app.finance.money import ZERO, Totals
from app.models.approvals import ApprovalEntity
from app.models.contacts import Vendor
from app.models.documents import LinkedEntity
from app.models.expenses import Expense, ExpenseStatus, PaymentStatus
from app.models.lines import ExpenseItem
from app.services.finance.approval_links import supersede_approvals
from app.services.finance.contacts import PossibleDuplicate, vendor_service
from app.services.finance.context import FinanceContext
from app.services.finance.document_links import mark_linked, require_linkable
from app.services.finance.inputs import Currency, InputModel, Lines, LongText, ShortText
from app.services.finance.lines import LineSets


def _category(value: str) -> str:
    if value not in EXPENSE_CATEGORIES:
        raise ValueError("Unknown expense category")
    return value


class ExpenseInput(InputModel):
    vendor_id: UUID | None = None
    expense_date: date
    category: Annotated[str, AfterValidator(_category)]
    description: LongText | None = None
    reference: ShortText | None = None  # the vendor's bill or receipt number
    # Omit to use the vendor's currency, else the organisation's.
    currency: Currency | None = None
    payment_status: PaymentStatus = PaymentStatus.UNPAID
    lines: Lines


class NewExpenseInput(ExpenseInput):
    """Creating an expense may name the document (receipt, bill) it came from."""

    document_id: UUID | None = None


class PaymentStatusInput(InputModel):
    payment_status: PaymentStatus
    version: int = Field(description="The expense version you last read.")


@dataclass(frozen=True)
class ExpenseView:
    expense: Expense
    vendor: Vendor | None
    lines: list[ExpenseItem] | None = None  # detail views only


@dataclass(frozen=True)
class VendorTotals:
    currency: str
    total: Decimal  # all expenses except cancelled
    unpaid: Decimal


def _same_reference(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return a.strip().casefold() == b.strip().casefold()


def duplicate_reasons(
    candidate: Expense, data: ExpenseInput, total: Decimal, currency: str
) -> list[str]:
    """Why an existing expense looks like the one being recorded (plan §4.5):
    same vendor (or both without one), and the same bill number or the same
    date and amount. Cancelled expenses never count."""
    if candidate.status == ExpenseStatus.CANCELLED or candidate.vendor_id != data.vendor_id:
        return []
    reasons = []
    if data.vendor_id and _same_reference(candidate.reference, data.reference):
        reasons.append("same_reference")
    if (
        candidate.expense_date == data.expense_date
        and candidate.total == total
        and candidate.currency == currency
    ):
        reasons.append("same_date_and_amount")
    return reasons


class ExpenseService:
    def __init__(self, ctx: FinanceContext) -> None:
        self._ctx = ctx
        self._org = ctx.organization_id
        self._vendors = vendor_service(ctx)
        self._lines = LineSets(self._org, ctx.expense_items, ExpenseItem, "expense_id")

    # --- Reads ------------------------------------------------------------------------

    async def search(
        self,
        *,
        q: str | None = None,
        status: ExpenseStatus | None = None,
        vendor_id: UUID | None = None,
        category: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> list[ExpenseView]:
        expenses = await self._ctx.expenses.list(self._org)
        vendors = {v.id: v for v in await self._ctx.vendors.list(self._org)}
        views = [
            ExpenseView(e, vendors.get(e.vendor_id) if e.vendor_id else None) for e in expenses
        ]

        def keep(v: ExpenseView) -> bool:
            e = v.expense
            if status and e.status != status:
                return False
            if vendor_id and e.vendor_id != vendor_id:
                return False
            if category and e.category != category:
                return False
            if date_from and e.expense_date < date_from:
                return False
            if date_to and e.expense_date > date_to:
                return False
            if q:
                needle = q.casefold()
                haystack = (e.description, e.reference, e.category, v.vendor and v.vendor.name)
                return any(needle in (h or "").casefold() for h in haystack)
            return True

        return sorted(
            filter(keep, views),
            key=lambda v: (v.expense.expense_date, v.expense.created_at),
            reverse=True,
        )

    async def get(self, expense_id: UUID) -> ExpenseView:
        return await self._view(await self._ctx.expenses.get(self._org, expense_id))

    async def for_vendor(self, vendor_id: UUID) -> tuple[list[ExpenseView], list[VendorTotals]]:
        """Vendor expense history (plan §4.2)."""
        views = await self.search(vendor_id=vendor_id)
        sums: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        for v in views:
            e = v.expense
            if e.status == ExpenseStatus.CANCELLED:
                continue
            sums[e.currency][0] += e.total
            if e.payment_status == PaymentStatus.UNPAID:
                sums[e.currency][1] += e.total
        return views, [VendorTotals(c, *s) for c, s in sorted(sums.items())]

    # --- Writes -----------------------------------------------------------------------

    async def create(
        self,
        data: ExpenseInput,
        *,
        allow_duplicate: bool = False,
        idempotency_key: str | None = None,
    ) -> ExpenseView:
        document_id = data.document_id if isinstance(data, NewExpenseInput) else None
        async with self._ctx.lock(self._org):
            if idempotency_key and (
                done := await self._ctx.expenses.existing(self._org, idempotency_key)
            ):
                return await self._view(done)
            if document_id:
                await require_linkable(self._ctx, document_id)
            vendor = await self._vendors.require_active(data.vendor_id) if data.vendor_id else None
            currency = require_currency(
                data.currency or (vendor and vendor.currency) or self._ctx.base_currency
            )
            expense_id = uuid4()
            line_set_id, items, totals = self._lines.build(expense_id, data.lines, currency)
            if not allow_duplicate:
                await self._refuse_duplicates(data, totals, currency)
            expense = Expense(
                id=expense_id,
                organization_id=self._org,
                vendor_id=data.vendor_id,
                vendor_name=vendor.name if vendor else None,
                expense_date=data.expense_date,
                category=data.category,
                description=data.description,
                reference=data.reference,
                currency=currency,
                subtotal=totals.subtotal,
                tax_total=totals.tax_total,
                total=totals.total,
                payment_status=data.payment_status,
                line_set_id=line_set_id,
                document_id=document_id,
                source="document" if document_id else "manual",
            )
            saved = await self._lines.commit(
                items,
                lambda: self._ctx.expenses.create(expense, idempotency_key=idempotency_key),
            )
            if document_id:
                await mark_linked(self._ctx, document_id, LinkedEntity.EXPENSE, saved.id)
            return ExpenseView(saved, vendor, items)

    async def update(
        self, expense_id: UUID, data: ExpenseInput, *, version: int, allow_duplicate: bool = False
    ) -> ExpenseView:
        async with self._ctx.lock(self._org):
            current = await self._ctx.expenses.get(self._org, expense_id)
            self._check_version(current, version)
            require_draft(current.status, "expense")
            vendor = None
            if data.vendor_id:
                vendor = (
                    await self._vendors.get(data.vendor_id)
                    if data.vendor_id == current.vendor_id
                    else await self._vendors.require_active(data.vendor_id)
                )
            currency = require_currency(data.currency or current.currency)
            line_set_id, items, totals = self._lines.build(expense_id, data.lines, currency)
            if not allow_duplicate:
                await self._refuse_duplicates(data, totals, currency, ignore=expense_id)
            changed = current.model_copy(
                update={
                    "vendor_id": data.vendor_id,
                    "vendor_name": vendor.name if vendor else None,
                    "expense_date": data.expense_date,
                    "category": data.category,
                    "description": data.description,
                    "reference": data.reference,
                    "currency": currency,
                    "subtotal": totals.subtotal,
                    "tax_total": totals.tax_total,
                    "total": totals.total,
                    "payment_status": data.payment_status,
                    "line_set_id": line_set_id,
                }
            )
            saved = await self._lines.commit(
                items, lambda: self._ctx.expenses.update(changed, expected_version=version)
            )
            await self._lines.prune(expense_id, keep=line_set_id)
            return ExpenseView(saved, vendor, items)

    async def act(self, expense_id: UUID, action: ExpenseAction, *, version: int) -> ExpenseView:
        async with self._ctx.lock(self._org):
            current = await self._ctx.expenses.get(self._org, expense_id)
            self._check_version(current, version)
            new_status = transition(
                EXPENSE_TRANSITIONS, action, current.status, is_manager=self._ctx.is_manager
            )
            saved = await self._ctx.expenses.update(
                current.model_copy(update={"status": new_status}), expected_version=version
            )
            if action in (ExpenseAction.RETURN_TO_DRAFT, ExpenseAction.CANCEL):
                verb = "cancelled" if action == ExpenseAction.CANCEL else "returned to draft"
                await supersede_approvals(
                    self._ctx,
                    ApprovalEntity.EXPENSE,
                    expense_id,
                    f"The expense was {verb} after it was submitted.",
                )
            return await self._view(saved)

    async def set_payment_status(self, expense_id: UUID, data: PaymentStatusInput) -> ExpenseView:
        if not self._ctx.is_manager:
            raise PermissionDeniedError("Only owners and admins can change payment status.")
        async with self._ctx.lock(self._org):
            current = await self._ctx.expenses.get(self._org, expense_id)
            self._check_version(current, data.version)
            if current.status == ExpenseStatus.CANCELLED:
                raise InvalidTransition("This expense is cancelled.")
            saved = await self._ctx.expenses.update(
                current.model_copy(update={"payment_status": data.payment_status}),
                expected_version=data.version,
            )
            return await self._view(saved)

    # --- Internals --------------------------------------------------------------------

    async def _view(self, expense: Expense) -> ExpenseView:
        vendor = None
        if expense.vendor_id:
            try:
                vendor = await self._vendors.get(expense.vendor_id)
            except Exception:
                vendor = None
        lines = await self._lines.read(expense.id, expense.line_set_id)
        return ExpenseView(expense, vendor, lines)

    async def _refuse_duplicates(
        self, data: ExpenseInput, totals: Totals, currency: str, ignore: UUID | None = None
    ) -> None:
        matches = [
            (e, reasons)
            for e in await self._ctx.expenses.list(self._org)
            if e.id != ignore and (reasons := duplicate_reasons(e, data, totals.total, currency))
        ]
        if matches:
            raise PossibleDuplicate(
                "This looks like an expense that is already recorded.",
                details={
                    "matches": [
                        {
                            "id": str(e.id),
                            "expense_date": e.expense_date.isoformat(),
                            "total": str(e.total),
                            "currency": e.currency,
                            "reference": e.reference,
                            "reasons": reasons,
                        }
                        for e, reasons in matches[:5]
                    ]
                },
            )

    @staticmethod
    def _check_version(current: Expense, version: int) -> None:
        if current.version != version:
            raise ConflictError(
                "This expense was changed by someone else. Reload and try again.",
                details={"expected_version": version, "actual_version": current.version},
            )
