"""Reimbursement claims (D-049).

Employees claim in the portal (EmployeeClaims); owners and admins decide in
the app (ReimbursementService):

- submit: the receipt (optional; without one the reason is required) goes to
  the employee's Drive folder first, then the row to the Reimbursements tab.
- approve: the claim becomes an approved expense (idempotency key
  "reimbursement:<id>", so a retry never books it twice), then the claim is
  marked APPROVED with the expense's id. The manager's approval *is* the
  approval of that expense.
- pay: pays the expense from a bank or cash account (D-047: a bank
  transaction), then the claim is marked PAID. If the expense is marked paid
  from the Expenses page instead, the claim reads as PAID too.
- reject (with a reason), withdraw (by the employee, while submitted).

The employee is emailed when a claim is approved, rejected or paid.
"""

import logging
import re
import uuid
from dataclasses import dataclass

from app.core.errors import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
    PermissionDeniedError,
)
from app.db.base import utc_now
from app.documents.files import check_upload, sniff_mime_type
from app.finance.categories import EXPENSE_CATEGORIES
from app.hr.claim_email import ClaimEvent
from app.hr.exits import has_left
from app.jobs.queue import JobQueue
from app.models.employees import Employee, EmployeeStatus
from app.models.expenses import Expense, ExpenseStatus, PaymentStatus
from app.models.reimbursements import (
    REIMBURSEMENT_CATEGORIES,
    Reimbursement,
    ReimbursementStatus,
)
from app.services.finance.context import FinanceContext
from app.services.finance.expenses import ExpenseInput, ExpenseService, PaymentStatusInput
from app.services.finance.inputs import LineIn
from app.services.hr.documents import MAX_PHOTO_BYTES
from app.services.hr.files import EmployeeFiles
from app.services.hr.inputs import ApproveInput, ClaimInput, PayInput, RejectInput

logger = logging.getLogger(__name__)

REIMBURSEMENT_NOTICE = "reimbursement_notice"
MAX_RECEIPT_BYTES = MAX_PHOTO_BYTES  # 5 MB
CLAIM_PREFIX = "RMB"
OLDEST_CLAIM_DAYS = 365


@dataclass(frozen=True)
class Receipt:
    content: bytes
    file_name: str | None


@dataclass(frozen=True)
class ClaimView:
    claim: Reimbursement
    status: ReimbursementStatus  # PAID when its expense was paid elsewhere
    expense_category: str  # what it is (or will be) booked under


def next_claim_number(existing: list[str]) -> str:
    numbers = [
        int(m.group(1)) for c in existing if (m := re.fullmatch(rf"{CLAIM_PREFIX}-(\d+)", c))
    ]
    return f"{CLAIM_PREFIX}-{max(numbers, default=0) + 1:04d}"


def _view(claim: Reimbursement, expense: Expense | None) -> ClaimView:
    status = claim.status
    if (
        status == ReimbursementStatus.APPROVED
        and expense is not None
        and expense.payment_status == PaymentStatus.PAID
    ):
        status = ReimbursementStatus.PAID
    booked = expense.category if expense else REIMBURSEMENT_CATEGORIES[claim.category]
    return ClaimView(claim, status, booked)


async def _views(ctx: FinanceContext, claims: list[Reimbursement]) -> list[ClaimView]:
    wanted = {c.expense_id for c in claims if c.expense_id}
    expenses = (
        {e.id: e for e in await ctx.expenses.list(ctx.organization_id) if e.id in wanted}
        if wanted
        else {}
    )
    views = [_view(c, expenses.get(c.expense_id) if c.expense_id else None) for c in claims]
    return sorted(views, key=lambda v: v.claim.submitted_at, reverse=True)


async def _expense_of(ctx: FinanceContext, claim: Reimbursement) -> Expense | None:
    if not claim.expense_id:
        return None
    try:
        return await ctx.expenses.get(ctx.organization_id, claim.expense_id)
    except NotFoundError:
        return None


def _check_version(claim: Reimbursement, version: int) -> None:
    if claim.version != version:
        raise ConflictError(
            "This claim changed since you opened it. Reload and try again.",
            details={"current_version": claim.version},
        )


async def queue_notice(
    queue: JobQueue, organization_id: uuid.UUID, claim_id: uuid.UUID, event: ClaimEvent
) -> None:
    await queue.enqueue(
        REIMBURSEMENT_NOTICE,
        {"reimbursement_id": str(claim_id), "event": event.value},
        organization_id=organization_id,
        dedupe_key=f"reimbursement-notice:{claim_id}:{event.value}",
    )


# --- The employee's side (portal) --------------------------------------------------------


class EmployeeClaims:
    """One employee's claims. `ctx` acts for the organisation, so every method
    checks that the claim is this employee's."""

    def __init__(self, ctx: FinanceContext, files: EmployeeFiles, employee_id: uuid.UUID) -> None:
        self._ctx = ctx
        self._files = files
        self._employee_id = employee_id

    async def employee(self) -> Employee:
        """Onboarded, and possibly left: after an exit the portal is read-only (D-050)."""
        employee = await self._ctx.employees.get(self._ctx.organization_id, self._employee_id)
        if employee.status == EmployeeStatus.INVITED:
            raise PermissionDeniedError("Your portal access is not active.")
        return employee

    async def working(self) -> Employee:
        """Still employed: new claims and withdrawals stop after the last working day."""
        employee = await self.employee()
        if employee.status == EmployeeStatus.EXITED or has_left(
            employee.last_working_day, self._ctx.today()
        ):
            raise PermissionDeniedError(
                "Your last working day has passed, so new claims can't be made here. "
                "Contact HR for anything still to be claimed."
            )
        return employee

    async def list(self) -> list[ClaimView]:
        claims = [
            c
            for c in await self._ctx.reimbursements.list(self._ctx.organization_id)
            if c.employee_id == self._employee_id
        ]
        return await _views(self._ctx, claims)

    async def get(self, claim_id: uuid.UUID) -> ClaimView:
        claim = await self._own(claim_id)
        return _view(claim, await _expense_of(self._ctx, claim))

    async def submit(
        self,
        data: ClaimInput,
        receipt: Receipt | None,
        *,
        idempotency_key: str | None = None,
    ) -> ClaimView:
        employee = await self.working()
        today = self._ctx.today()
        problems: dict[str, str] = {}
        if data.expense_date > today:
            problems["expense_date"] = "The date can't be in the future."
        elif (today - data.expense_date).days > OLDEST_CLAIM_DAYS:
            problems["expense_date"] = "Claims older than a year can't be made here. Ask HR."
        checked = None
        if receipt is not None:
            try:
                checked = check_upload(
                    receipt.content, receipt.file_name, max_bytes=MAX_RECEIPT_BYTES
                )
            except DomainValidationError as exc:
                problems["receipt"] = exc.message
        elif not data.no_receipt_reason or len(data.no_receipt_reason) < 10:
            problems["no_receipt_reason"] = (
                "Attach the receipt, or explain in a sentence why there is none."
            )
        if problems:
            raise DomainValidationError(
                "Some details need attention: " + "; ".join(problems.values()),
                details={"fields": problems},
            )

        org = self._ctx.organization_id
        claim_id = uuid.uuid4()
        async with self._ctx.lock(org):
            if idempotency_key and (
                done := await self._ctx.reimbursements.existing(org, idempotency_key)
            ):
                return _view(done, None)
            number = next_claim_number(
                [c.claim_number for c in await self._ctx.reimbursements.list(org)]
            )
            file_id = None
            if checked is not None:
                folder = employee.drive_folder_id or await self._files.folder(employee)
                file_id = await self._files.put(
                    employee.id,
                    folder,
                    f"receipt:{claim_id}",
                    f"{number} {checked.file_name}",
                    checked.mime_type,
                    checked.content,
                )
            claim = Reimbursement(
                id=claim_id,
                organization_id=org,
                claim_number=number,
                employee_id=employee.id,
                employee_code=employee.employee_code,
                employee_name=employee.name,
                expense_date=data.expense_date,
                category=data.category,
                description=data.description,
                amount=data.amount,
                currency=self._ctx.base_currency,
                receipt_file_id=file_id,
                no_receipt_reason=None if file_id else data.no_receipt_reason,
                submitted_at=utc_now(),
                source="portal",
            )
            try:
                saved = await self._ctx.reimbursements.create(
                    claim, idempotency_key=idempotency_key
                )
            except Exception:
                if file_id:
                    await self._files.discard(file_id)
                raise
        logger.info(
            "reimbursement claimed",
            extra={"organization_id": str(org), "reimbursement_id": str(saved.id)},
        )
        return _view(saved, None)

    async def withdraw(self, claim_id: uuid.UUID, version: int) -> ClaimView:
        await self.working()
        org = self._ctx.organization_id
        async with self._ctx.lock(org):
            claim = await self._own(claim_id)
            _check_version(claim, version)
            if claim.status != ReimbursementStatus.SUBMITTED:
                raise DomainValidationError("Only a claim that is still waiting can be withdrawn.")
            saved = await self._ctx.reimbursements.update(
                claim.model_copy(update={"status": ReimbursementStatus.WITHDRAWN}),
                expected_version=version,
            )
        return _view(saved, None)

    async def receipt(self, claim_id: uuid.UUID) -> tuple[bytes, str]:
        claim = await self._own(claim_id)
        return await _receipt(self._files, claim)

    async def _own(self, claim_id: uuid.UUID) -> Reimbursement:
        try:
            claim = await self._ctx.reimbursements.get(self._ctx.organization_id, claim_id)
        except NotFoundError:
            claim = None
        if claim is None or claim.employee_id != self._employee_id:
            raise NotFoundError("No such claim.")
        return claim


async def _receipt(files: EmployeeFiles | None, claim: Reimbursement) -> tuple[bytes, str]:
    if not claim.receipt_file_id or files is None:
        raise NotFoundError("This claim has no receipt.")
    content = await files.get(claim.receipt_file_id, max_bytes=MAX_RECEIPT_BYTES + 1)
    return content, sniff_mime_type(content) or "application/octet-stream"


# --- Owners and admins ---------------------------------------------------------------------


class ReimbursementService:
    def __init__(
        self,
        ctx: FinanceContext,
        files: EmployeeFiles | None,
        queue: JobQueue,
        *,
        decided_by: str,
    ) -> None:
        self._ctx = ctx
        self._files = files
        self._queue = queue
        self._decided_by = decided_by
        self._org = ctx.organization_id

    async def list(self, status: ReimbursementStatus | None = None) -> list[ClaimView]:
        self._require_manager()
        views = await _views(self._ctx, await self._ctx.reimbursements.list(self._org))
        return [v for v in views if status is None or v.status == status]

    async def get(self, claim_id: uuid.UUID) -> ClaimView:
        self._require_manager()
        claim = await self._ctx.reimbursements.get(self._org, claim_id)
        return _view(claim, await _expense_of(self._ctx, claim))

    async def receipt(self, claim_id: uuid.UUID) -> tuple[bytes, str]:
        self._require_manager()
        return await _receipt(self._files, await self._ctx.reimbursements.get(self._org, claim_id))

    async def approve(self, claim_id: uuid.UUID, data: ApproveInput) -> ClaimView:
        self._require_manager()
        claim = await self._ctx.reimbursements.get(self._org, claim_id)
        _check_version(claim, data.version)
        if claim.status != ReimbursementStatus.SUBMITTED:
            raise DomainValidationError("Only a waiting claim can be approved.")
        category = data.expense_category or REIMBURSEMENT_CATEGORIES[claim.category]
        if category not in EXPENSE_CATEGORIES:
            raise DomainValidationError(
                "Unknown expense category.",
                details={"fields": {"expense_category": "Choose a category from the list"}},
            )

        # The expense first (idempotent), then the claim: a retry finds the same expense.
        expense = await self._book(claim, category)
        async with self._ctx.lock(self._org):
            current = await self._ctx.reimbursements.get(self._org, claim_id)
            _check_version(current, data.version)
            saved = await self._ctx.reimbursements.update(
                current.model_copy(
                    update={
                        "status": ReimbursementStatus.APPROVED,
                        "decided_at": utc_now(),
                        "decided_by": self._decided_by,
                        "decision_note": data.note,
                        "expense_id": expense.id,
                    }
                ),
                expected_version=data.version,
            )
        await queue_notice(self._queue, self._org, saved.id, ClaimEvent.APPROVED)
        return _view(saved, expense)

    async def reject(self, claim_id: uuid.UUID, data: RejectInput) -> ClaimView:
        self._require_manager()
        async with self._ctx.lock(self._org):
            claim = await self._ctx.reimbursements.get(self._org, claim_id)
            _check_version(claim, data.version)
            if claim.status != ReimbursementStatus.SUBMITTED:
                raise DomainValidationError("Only a waiting claim can be rejected.")
            saved = await self._ctx.reimbursements.update(
                claim.model_copy(
                    update={
                        "status": ReimbursementStatus.REJECTED,
                        "decided_at": utc_now(),
                        "decided_by": self._decided_by,
                        "decision_note": data.note,
                    }
                ),
                expected_version=data.version,
            )
        await queue_notice(self._queue, self._org, saved.id, ClaimEvent.REJECTED)
        return _view(saved, None)

    async def pay(self, claim_id: uuid.UUID, data: PayInput) -> ClaimView:
        self._require_manager()
        claim = await self._ctx.reimbursements.get(self._org, claim_id)
        _check_version(claim, data.version)
        if claim.status != ReimbursementStatus.APPROVED or not claim.expense_id:
            raise DomainValidationError("Approve the claim before paying it.")
        expense = await self._ctx.expenses.get(self._org, claim.expense_id)
        if expense.payment_status != PaymentStatus.PAID:
            view = await ExpenseService(self._ctx).set_payment_status(
                expense.id,
                PaymentStatusInput(
                    payment_status=PaymentStatus.PAID,
                    version=expense.version,
                    account_id=data.account_id,
                    payment_date=data.payment_date,
                    reference=data.reference or claim.claim_number,
                ),
            )
            expense = view.expense
        async with self._ctx.lock(self._org):
            current = await self._ctx.reimbursements.get(self._org, claim_id)
            _check_version(current, data.version)
            saved = await self._ctx.reimbursements.update(
                current.model_copy(
                    update={
                        "status": ReimbursementStatus.PAID,
                        "paid_at": utc_now(),
                        "payment_reference": data.reference,
                    }
                ),
                expected_version=data.version,
            )
        await queue_notice(self._queue, self._org, saved.id, ClaimEvent.PAID)
        return _view(saved, expense)

    async def _book(self, claim: Reimbursement, category: str) -> Expense:
        """The approved expense for this claim, made once."""
        who = f"{claim.employee_name} ({claim.employee_code})"
        view = await ExpenseService(self._ctx).create(
            ExpenseInput(
                expense_date=claim.expense_date,
                category=category,
                description=f"Reimbursement {claim.claim_number} to {who}: {claim.description}"[
                    :2000
                ],
                reference=claim.claim_number,
                currency=claim.currency,
                lines=[
                    LineIn(
                        description=f"{claim.category}: {claim.description}"[:500],
                        unit_price=claim.amount,
                    )
                ],
            ),
            allow_duplicate=True,
            idempotency_key=f"reimbursement:{claim.id}",
        )
        expense = view.expense
        if expense.status == ExpenseStatus.APPROVED:
            return expense
        async with self._ctx.lock(self._org):
            current = await self._ctx.expenses.get(self._org, expense.id)
            return await self._ctx.expenses.update(
                current.model_copy(
                    update={
                        "status": ExpenseStatus.APPROVED,
                        "source": "reimbursement",
                        "vendor_name": who,
                    }
                ),
                expected_version=current.version,
            )

    def _require_manager(self) -> None:
        if not self._ctx.is_manager:
            raise PermissionDeniedError("Only owners and admins can see and decide claims.")
