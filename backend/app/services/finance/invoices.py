"""Invoices (plan §4.3): drafting, numbering, lifecycle, payments, history."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from pydantic import Field

from app.core.errors import ConflictError, DomainValidationError, PermissionDeniedError
from app.finance.currency import minor_units, require_currency
from app.finance.lifecycle import (
    INVOICE_TRANSITIONS,
    PAYABLE,
    InvalidTransition,
    InvoiceAction,
    display_status,
    require_draft,
    status_after_payment,
    transition,
)
from app.finance.money import ZERO, quantize
from app.finance.numbering import next_invoice_number, same_number
from app.models.approvals import ApprovalEntity
from app.models.banking import BankTransaction, TransactionKind
from app.models.contacts import Customer
from app.models.documents import LinkedEntity
from app.models.invoices import Invoice, InvoiceStatus
from app.models.lines import InvoiceItem
from app.services.finance.approval_links import supersede_approvals
from app.services.finance.banking import account_for, mark_void, post, readable_transactions
from app.services.finance.contacts import customer_service
from app.services.finance.context import FinanceContext
from app.services.finance.document_links import mark_linked, require_linkable
from app.services.finance.inputs import Amount, Currency, InputModel, Lines, LongText, ShortText
from app.services.finance.lines import LineSets

DEFAULT_PAYMENT_TERMS_DAYS = 30


class InvoiceInput(InputModel):
    customer_id: UUID
    # Omit for the next number in sequence (INV-00001, …). On update: keep current.
    invoice_number: ShortText | None = None
    issue_date: date
    # Omit to use the customer's payment terms (or 30 days).
    due_date: date | None = None
    # Omit to use the customer's currency, else the organisation's.
    currency: Currency | None = None
    notes: LongText | None = None
    lines: Lines


class NewInvoiceInput(InvoiceInput):
    """Creating an invoice may name the document it was read from."""

    document_id: UUID | None = None


class PaymentInput(InputModel):
    amount: Amount
    version: int = Field(description="The invoice version you last read.")
    # The bank or cash account it arrived in (D-047). Omit for the default account.
    account_id: UUID | None = None
    # Omit for today.
    payment_date: date | None = None
    reference: ShortText | None = None  # UTR, cheque number


class DuplicateInvoiceNumber(ConflictError):
    code = "duplicate_invoice_number"


@dataclass(frozen=True)
class InvoiceView:
    invoice: Invoice
    customer: Customer | None  # None only if the customer row is missing or unreadable
    status: InvoiceStatus  # as displayed: OVERDUE instead of SENT past the due date
    lines: list[InvoiceItem] | None = None  # detail views only
    receipts: list[BankTransaction] | None = None  # detail views only, incl. void ones


@dataclass(frozen=True)
class CurrencyTotals:
    currency: str
    invoiced: Decimal  # approved and later, excluding cancelled
    paid: Decimal
    outstanding: Decimal


class InvoiceService:
    def __init__(self, ctx: FinanceContext) -> None:
        self._ctx = ctx
        self._org = ctx.organization_id
        self._customers = customer_service(ctx)
        self._lines = LineSets(self._org, ctx.invoice_items, InvoiceItem, "invoice_id")

    # --- Reads ------------------------------------------------------------------------

    async def search(
        self,
        *,
        q: str | None = None,
        status: InvoiceStatus | None = None,
        customer_id: UUID | None = None,
    ) -> list[InvoiceView]:
        invoices = await self._ctx.invoices.list(self._org)
        customers = {c.id: c for c in await self._ctx.customers.list(self._org)}
        today = self._ctx.today()
        views = [
            InvoiceView(i, customers.get(i.customer_id), display_status(i, today)) for i in invoices
        ]
        if status:
            views = [v for v in views if v.status == status]
        if customer_id:
            views = [v for v in views if v.invoice.customer_id == customer_id]
        if q:
            needle = q.casefold()
            views = [
                v
                for v in views
                if needle in v.invoice.invoice_number.casefold()
                or (v.customer and needle in v.customer.name.casefold())
            ]
        return sorted(
            views, key=lambda v: (v.invoice.issue_date, v.invoice.invoice_number), reverse=True
        )

    async def get(self, invoice_id: UUID) -> InvoiceView:
        invoice = await self._ctx.invoices.get(self._org, invoice_id)
        return await self._view(invoice)

    async def for_customer(
        self, customer_id: UUID
    ) -> tuple[list[InvoiceView], list[CurrencyTotals]]:
        """Customer transaction history (plan §4.1)."""
        views = await self.search(customer_id=customer_id)
        sums: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
        for v in views:
            i = v.invoice
            if i.status in (InvoiceStatus.DRAFT, InvoiceStatus.PENDING_APPROVAL):
                continue
            if i.status == InvoiceStatus.CANCELLED:
                continue
            s = sums[i.currency]
            s[0] += i.total
            s[1] += i.amount_paid
            if i.status in PAYABLE:
                s[2] += i.balance
        totals = [CurrencyTotals(c, *s) for c, s in sorted(sums.items())]
        return views, totals

    # --- Writes -----------------------------------------------------------------------

    async def create(
        self, data: InvoiceInput, *, idempotency_key: str | None = None
    ) -> InvoiceView:
        document_id = data.document_id if isinstance(data, NewInvoiceInput) else None
        async with self._ctx.lock(self._org):
            if idempotency_key and (
                done := await self._ctx.invoices.existing(self._org, idempotency_key)
            ):
                return await self._view(done)
            if document_id:
                await require_linkable(self._ctx, document_id)
            customer = await self._customers.require_active(data.customer_id)
            existing = await self._ctx.invoices.list(self._org)
            number = data.invoice_number or next_invoice_number(i.invoice_number for i in existing)
            self._refuse_taken_number(number, existing)

            currency = require_currency(
                data.currency or customer.currency or self._ctx.base_currency
            )
            due = self._due_date(data, customer)
            invoice_id = uuid4()
            line_set_id, items, totals = self._lines.build(invoice_id, data.lines, currency)
            invoice = Invoice(
                id=invoice_id,
                organization_id=self._org,
                invoice_number=number,
                customer_id=customer.id,
                customer_name=customer.name,
                issue_date=data.issue_date,
                due_date=due,
                currency=currency,
                subtotal=totals.subtotal,
                tax_total=totals.tax_total,
                total=totals.total,
                notes=data.notes,
                line_set_id=line_set_id,
                document_id=document_id,
                source="document" if document_id else "manual",
            )
            saved = await self._lines.commit(
                items,
                lambda: self._ctx.invoices.create(invoice, idempotency_key=idempotency_key),
            )
            if document_id:
                await mark_linked(self._ctx, document_id, LinkedEntity.INVOICE, saved.id)
            return InvoiceView(saved, customer, display_status(saved, self._ctx.today()), items)

    async def update(self, invoice_id: UUID, data: InvoiceInput, *, version: int) -> InvoiceView:
        """Replace a draft's details and lines."""
        async with self._ctx.lock(self._org):
            current = await self._ctx.invoices.get(self._org, invoice_id)
            self._check_version(current, version)
            require_draft(current.status, "invoice")
            customer = (
                await self._customers.get(current.customer_id)
                if data.customer_id == current.customer_id
                else await self._customers.require_active(data.customer_id)
            )
            number = data.invoice_number or current.invoice_number
            if not same_number(number, current.invoice_number):
                others = [i for i in await self._ctx.invoices.list(self._org) if i.id != invoice_id]
                self._refuse_taken_number(number, others)

            currency = require_currency(data.currency or current.currency)
            line_set_id, items, totals = self._lines.build(invoice_id, data.lines, currency)
            changed = current.model_copy(
                update={
                    "invoice_number": number,
                    "customer_id": customer.id,
                    "customer_name": customer.name if customer else current.customer_name,
                    "issue_date": data.issue_date,
                    "due_date": self._due_date(data, customer),
                    "currency": currency,
                    "subtotal": totals.subtotal,
                    "tax_total": totals.tax_total,
                    "total": totals.total,
                    "notes": data.notes,
                    "line_set_id": line_set_id,
                }
            )
            saved = await self._lines.commit(
                items, lambda: self._ctx.invoices.update(changed, expected_version=version)
            )
            await self._lines.prune(invoice_id, keep=line_set_id)
            return InvoiceView(saved, customer, display_status(saved, self._ctx.today()), items)

    async def act(self, invoice_id: UUID, action: InvoiceAction, *, version: int) -> InvoiceView:
        async with self._ctx.lock(self._org):
            current = await self._ctx.invoices.get(self._org, invoice_id)
            self._check_version(current, version)
            new_status = transition(
                INVOICE_TRANSITIONS, action, current.status, is_manager=self._ctx.is_manager
            )
            saved = await self._ctx.invoices.update(
                current.model_copy(update={"status": new_status}), expected_version=version
            )
            if action in (InvoiceAction.RETURN_TO_DRAFT, InvoiceAction.CANCEL):
                verb = "cancelled" if action == InvoiceAction.CANCEL else "returned to draft"
                await supersede_approvals(
                    self._ctx,
                    ApprovalEntity.INVOICE,
                    invoice_id,
                    f"The invoice was {verb} after it was submitted.",
                )
            return await self._view(saved)

    async def record_payment(self, invoice_id: UUID, payment: PaymentInput) -> InvoiceView:
        if not self._ctx.is_manager:
            raise PermissionDeniedError("Only owners and admins can record payments.")
        async with self._ctx.lock(self._org):
            current = await self._ctx.invoices.get(self._org, invoice_id)
            self._check_version(current, payment.version)
            if current.status not in PAYABLE:
                raise InvalidTransition(
                    "Payments can only be recorded on approved or sent invoices.",
                    details={"status": current.status},
                )
            amount = payment.amount
            if quantize(amount, current.currency) != amount:
                raise DomainValidationError(
                    f"{current.currency} amounts have at most "
                    f"{minor_units(current.currency)} decimal places."
                )
            if amount > current.balance:
                raise DomainValidationError(
                    f"The payment is more than the {current.balance} {current.currency} due.",
                    details={"balance": str(current.balance)},
                )
            account = await account_for(self._ctx, payment.account_id, current.currency)
            receipt = None
            if account:
                receipt = await post(
                    self._ctx,
                    account,
                    TransactionKind.RECEIPT,
                    amount,
                    payment.payment_date or self._ctx.today(),
                    invoice_id=current.id,
                    party=current.customer_name,
                    reference=payment.reference,
                    description=f"Payment for {current.invoice_number}",
                )
            paid = current.amount_paid + amount
            try:
                saved = await self._ctx.invoices.update(
                    current.model_copy(
                        update={
                            "amount_paid": paid,
                            "status": status_after_payment(current.total, paid),
                        }
                    ),
                    expected_version=payment.version,
                )
            except Exception:
                # Keep the account's balance true: the invoice didn't take the payment.
                if receipt:
                    await mark_void(self._ctx, receipt, "The invoice could not be updated.")
                raise
            return await self._view(saved)

    # --- Internals --------------------------------------------------------------------

    async def _view(self, invoice: Invoice) -> InvoiceView:
        try:
            customer: Customer | None = await self._customers.get(invoice.customer_id)
        except Exception:
            customer = None
        lines = await self._lines.read(invoice.id, invoice.line_set_id)
        known = await readable_transactions(self._ctx)
        receipts = (
            None
            if known is None
            else sorted(
                (t for t in known if t.invoice_id == invoice.id),
                key=lambda t: (t.transaction_date, t.created_at),
            )
        )
        return InvoiceView(
            invoice, customer, display_status(invoice, self._ctx.today()), lines, receipts
        )

    @staticmethod
    def _check_version(current: Invoice, version: int) -> None:
        # Checked up front so a stale edit fails before anything is written.
        if current.version != version:
            raise ConflictError(
                "This invoice was changed by someone else. Reload and try again.",
                details={"expected_version": version, "actual_version": current.version},
            )

    @staticmethod
    def _refuse_taken_number(number: str, invoices: list[Invoice]) -> None:
        taken = next((i for i in invoices if same_number(i.invoice_number, number)), None)
        if taken:
            raise DuplicateInvoiceNumber(
                f"Invoice number {number} is already used.",
                details={"invoice_number": number, "id": str(taken.id)},
            )

    @staticmethod
    def _due_date(data: InvoiceInput, customer: Customer) -> date:
        terms = customer.payment_terms_days
        due = data.due_date or data.issue_date + timedelta(
            days=DEFAULT_PAYMENT_TERMS_DAYS if terms is None else terms
        )
        if due < data.issue_date:
            raise DomainValidationError("The due date can't be before the issue date.")
        return due
