"""Approval workflow (plan §7).

GET   /organizations/{id}/approvals                 ?group=, entity_id= (Filter in the service)
GET   /organizations/{id}/approvals/{rid}           request, record now, checks, source, history
POST  /organizations/{id}/approvals/{rid}/approve   {version, note?}
POST  /organizations/{id}/approvals/{rid}/reject    {version, reason}
POST  /organizations/{id}/approvals/{rid}/withdraw  {version, reason?}
POST  /organizations/{id}/approvals/{rid}/retry     {version}

Requests are created by submitting a record (invoices/expenses `actions/submit`).
Every decision names the request version the person reviewed.
"""

import uuid

from fastapi import APIRouter

from app.api.deps import ApprovalsDep
from app.api.schemas.approvals import (
    ApprovalDetailOut,
    ApprovalOut,
    DecisionIn,
    RejectIn,
    VersionOnly,
    WithdrawIn,
)
from app.services.approvals.service import ApprovalService, Filter

router = APIRouter(prefix="/organizations/{organization_id}/approvals", tags=["approvals"])


async def _detail(approvals: ApprovalService, request_id: uuid.UUID) -> ApprovalDetailOut:
    return ApprovalDetailOut.from_view(await approvals.get(request_id), approvals.ctx.today())


@router.get("", response_model=list[ApprovalOut])
async def list_approvals(
    approvals: ApprovalsDep, group: Filter = Filter.ALL, entity_id: uuid.UUID | None = None
) -> list[ApprovalOut]:
    return [ApprovalOut.of(r) for r in await approvals.search(group=group, entity_id=entity_id)]


@router.get("/{request_id}", response_model=ApprovalDetailOut)
async def get_approval(request_id: uuid.UUID, approvals: ApprovalsDep) -> ApprovalDetailOut:
    return await _detail(approvals, request_id)


@router.post("/{request_id}/approve", response_model=ApprovalDetailOut)
async def approve(
    request_id: uuid.UUID, body: DecisionIn, approvals: ApprovalsDep
) -> ApprovalDetailOut:
    await approvals.approve(request_id, version=body.version, note=body.note)
    return await _detail(approvals, request_id)


@router.post("/{request_id}/reject", response_model=ApprovalDetailOut)
async def reject(
    request_id: uuid.UUID, body: RejectIn, approvals: ApprovalsDep
) -> ApprovalDetailOut:
    await approvals.reject(request_id, version=body.version, reason=body.reason)
    return await _detail(approvals, request_id)


@router.post("/{request_id}/withdraw", response_model=ApprovalDetailOut)
async def withdraw(
    request_id: uuid.UUID, body: WithdrawIn, approvals: ApprovalsDep
) -> ApprovalDetailOut:
    await approvals.withdraw(request_id, version=body.version, reason=body.reason)
    return await _detail(approvals, request_id)


@router.post("/{request_id}/retry", response_model=ApprovalDetailOut)
async def retry(
    request_id: uuid.UUID, body: VersionOnly, approvals: ApprovalsDep
) -> ApprovalDetailOut:
    await approvals.retry(request_id, version=body.version)
    return await _detail(approvals, request_id)
