"""Expenses (plan §4.4).

GET   /organizations/{id}/expenses       ?q=&status=&vendor_id=&category=&date_from=&date_to=
POST  /organizations/{id}/expenses       ?allow_duplicate=   Idempotency-Key
GET   /organizations/{id}/expenses/{eid}
PUT   /organizations/{id}/expenses/{eid} ?allow_duplicate=   drafts only
POST  /organizations/{id}/expenses/{eid}/actions/{action}
POST  /organizations/{id}/expenses/{eid}/payment-status
"""

import uuid
from datetime import date

from fastapi import APIRouter, status

from app.api.deps import ApprovalsDep, FinanceDep
from app.api.params import AllowDuplicate, IdempotencyKey
from app.api.schemas.finance import ExpenseOut, ExpenseUpdate
from app.finance.lifecycle import ExpenseAction
from app.models.approvals import ApprovalEntity
from app.models.expenses import ExpenseStatus
from app.services.finance.expenses import ExpenseService, NewExpenseInput, PaymentStatusInput
from app.services.finance.inputs import VersionIn

router = APIRouter(prefix="/organizations/{organization_id}/expenses", tags=["expenses"])


@router.get("", response_model=list[ExpenseOut])
async def list_expenses(
    finance: FinanceDep,
    q: str | None = None,
    status: ExpenseStatus | None = None,
    vendor_id: uuid.UUID | None = None,
    category: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[ExpenseOut]:
    views = await ExpenseService(finance).search(
        q=q,
        status=status,
        vendor_id=vendor_id,
        category=category,
        date_from=date_from,
        date_to=date_to,
    )
    return [ExpenseOut.of(v) for v in views]


@router.post("", response_model=ExpenseOut, status_code=status.HTTP_201_CREATED)
async def create_expense(
    body: NewExpenseInput,
    finance: FinanceDep,
    idempotency_key: IdempotencyKey = None,
    allow_duplicate: AllowDuplicate = False,
) -> ExpenseOut:
    view = await ExpenseService(finance).create(
        body, allow_duplicate=allow_duplicate, idempotency_key=idempotency_key
    )
    return ExpenseOut.of(view)


@router.get("/{expense_id}", response_model=ExpenseOut)
async def get_expense(expense_id: uuid.UUID, finance: FinanceDep) -> ExpenseOut:
    return ExpenseOut.of(await ExpenseService(finance).get(expense_id))


@router.put("/{expense_id}", response_model=ExpenseOut)
async def update_expense(
    expense_id: uuid.UUID,
    body: ExpenseUpdate,
    finance: FinanceDep,
    allow_duplicate: AllowDuplicate = False,
) -> ExpenseOut:
    view = await ExpenseService(finance).update(
        expense_id, body, version=body.version, allow_duplicate=allow_duplicate
    )
    return ExpenseOut.of(view)


@router.post("/{expense_id}/actions/{action}", response_model=ExpenseOut)
async def expense_action(
    expense_id: uuid.UUID, action: ExpenseAction, body: VersionIn, approvals: ApprovalsDep
) -> ExpenseOut:
    """submit · approve · return_to_draft · cancel

    Submitting and approving go through the approval workflow: `submit` opens
    an approval request; `approve` approves it (or, for a draft, submits and
    approves at once, if the approval policy lets this person approve their own).
    """
    if action in (ExpenseAction.SUBMIT, ExpenseAction.APPROVE):
        run = approvals.submit if action == ExpenseAction.SUBMIT else approvals.approve_record
        await run(ApprovalEntity.EXPENSE, expense_id, version=body.version)
        return ExpenseOut.of(await ExpenseService(approvals.ctx).get(expense_id))
    service = ExpenseService(approvals.ctx)
    return ExpenseOut.of(await service.act(expense_id, action, version=body.version))


@router.post("/{expense_id}/payment-status", response_model=ExpenseOut)
async def set_payment_status(
    expense_id: uuid.UUID, body: PaymentStatusInput, finance: FinanceDep
) -> ExpenseOut:
    return ExpenseOut.of(await ExpenseService(finance).set_payment_status(expense_id, body))
