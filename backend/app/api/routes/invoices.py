"""Invoices (plan §4.3).

GET   /organizations/{id}/invoices                 ?q=&status=&customer_id=
POST  /organizations/{id}/invoices                 Idempotency-Key
GET   /organizations/{id}/invoices/{iid}
PUT   /organizations/{id}/invoices/{iid}           drafts only
POST  /organizations/{id}/invoices/{iid}/actions/{action}
POST  /organizations/{id}/invoices/{iid}/payments
"""

import uuid

from fastapi import APIRouter, status

from app.api.deps import ApprovalsDep, FinanceDep
from app.api.params import IdempotencyKey
from app.api.schemas.finance import InvoiceOut, InvoiceUpdate
from app.finance.lifecycle import InvoiceAction
from app.models.approvals import ApprovalEntity
from app.models.invoices import InvoiceStatus
from app.services.finance.inputs import VersionIn
from app.services.finance.invoices import InvoiceService, NewInvoiceInput, PaymentInput

router = APIRouter(prefix="/organizations/{organization_id}/invoices", tags=["invoices"])


@router.get("", response_model=list[InvoiceOut])
async def list_invoices(
    finance: FinanceDep,
    q: str | None = None,
    status: InvoiceStatus | None = None,
    customer_id: uuid.UUID | None = None,
) -> list[InvoiceOut]:
    views = await InvoiceService(finance).search(q=q, status=status, customer_id=customer_id)
    return [InvoiceOut.of(v) for v in views]


@router.post("", response_model=InvoiceOut, status_code=status.HTTP_201_CREATED)
async def create_invoice(
    body: NewInvoiceInput, finance: FinanceDep, idempotency_key: IdempotencyKey = None
) -> InvoiceOut:
    return InvoiceOut.of(
        await InvoiceService(finance).create(body, idempotency_key=idempotency_key)
    )


@router.get("/{invoice_id}", response_model=InvoiceOut)
async def get_invoice(invoice_id: uuid.UUID, finance: FinanceDep) -> InvoiceOut:
    return InvoiceOut.of(await InvoiceService(finance).get(invoice_id))


@router.put("/{invoice_id}", response_model=InvoiceOut)
async def update_invoice(
    invoice_id: uuid.UUID, body: InvoiceUpdate, finance: FinanceDep
) -> InvoiceOut:
    return InvoiceOut.of(
        await InvoiceService(finance).update(invoice_id, body, version=body.version)
    )


@router.post("/{invoice_id}/actions/{action}", response_model=InvoiceOut)
async def invoice_action(
    invoice_id: uuid.UUID, action: InvoiceAction, body: VersionIn, approvals: ApprovalsDep
) -> InvoiceOut:
    """submit · approve · return_to_draft · mark_sent · cancel

    Submitting and approving go through the approval workflow: `submit` opens
    an approval request; `approve` approves it (or, for a draft, submits and
    approves at once, if the approval policy lets this person approve their own).
    """
    if action in (InvoiceAction.SUBMIT, InvoiceAction.APPROVE):
        run = approvals.submit if action == InvoiceAction.SUBMIT else approvals.approve_record
        await run(ApprovalEntity.INVOICE, invoice_id, version=body.version)
        return InvoiceOut.of(await InvoiceService(approvals.ctx).get(invoice_id))
    service = InvoiceService(approvals.ctx)
    return InvoiceOut.of(await service.act(invoice_id, action, version=body.version))


@router.post("/{invoice_id}/payments", response_model=InvoiceOut)
async def record_payment(
    invoice_id: uuid.UUID, body: PaymentInput, finance: FinanceDep
) -> InvoiceOut:
    return InvoiceOut.of(await InvoiceService(finance).record_payment(invoice_id, body))
