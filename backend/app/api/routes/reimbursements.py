"""Reimbursement claims, for owners and admins (D-049). Employees claim in the
portal (routes/portal.py).

GET  /organizations/{id}/reimbursements?status=     claims, newest first
GET  /organizations/{id}/reimbursements/{rid}
GET  /organizations/{id}/reimbursements/{rid}/receipt
POST /organizations/{id}/reimbursements/{rid}/approve  {version, note?, expense_category?}
POST /organizations/{id}/reimbursements/{rid}/reject   {version, note}
POST /organizations/{id}/reimbursements/{rid}/pay      {version, account_id?, payment_date?,
                                                        reference?}
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import (
    CurrentUserDep,
    OrganizationServiceDep,
    SettingsDep,
    SpreadsheetServiceDep,
)
from app.api.schemas.hr import ReimbursementOut
from app.models.reimbursements import ReimbursementStatus
from app.services.hr.files import EmployeeFiles
from app.services.hr.inputs import ApproveInput, PayInput, RejectInput
from app.services.hr.reimbursements import ReimbursementService

router = APIRouter(prefix="/organizations/{organization_id}/reimbursements", tags=["hr"])


async def get_reimbursements(
    request: Request,
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> ReimbursementService:
    membership = await orgs.get_membership(user, organization_id)
    org = membership.organization
    state = request.app.state
    files = (
        EmployeeFiles(state.google_workspace.drive(org.owner_user_id), org.id, org.drive_folder_id)
        if org.drive_folder_id
        else None
    )
    return ReimbursementService(
        spreadsheets.finance_context(membership, actor=f"user:{user.email}"),
        files,
        state.job_queue,
        decided_by=user.email,
    )


ReimbursementsDep = Annotated[ReimbursementService, Depends(get_reimbursements)]


@router.get("", response_model=list[ReimbursementOut])
async def list_claims(
    service: ReimbursementsDep, status: ReimbursementStatus | None = None
) -> list[ReimbursementOut]:
    return [ReimbursementOut.of(v) for v in await service.list(status)]


@router.get("/{claim_id}", response_model=ReimbursementOut)
async def get_claim(claim_id: uuid.UUID, service: ReimbursementsDep) -> ReimbursementOut:
    return ReimbursementOut.of(await service.get(claim_id))


@router.get("/{claim_id}/receipt")
async def claim_receipt(
    claim_id: uuid.UUID, service: ReimbursementsDep, settings: SettingsDep
) -> Response:
    content, mime = await service.receipt(claim_id)
    return Response(
        content,
        media_type=mime,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "frame-ancestors " + " ".join(settings.cors_origins),
            "Content-Disposition": "inline; filename=receipt",
        },
    )


@router.post("/{claim_id}/approve", response_model=ReimbursementOut)
async def approve(
    claim_id: uuid.UUID, body: ApproveInput, service: ReimbursementsDep
) -> ReimbursementOut:
    return ReimbursementOut.of(await service.approve(claim_id, body))


@router.post("/{claim_id}/reject", response_model=ReimbursementOut)
async def reject(
    claim_id: uuid.UUID, body: RejectInput, service: ReimbursementsDep
) -> ReimbursementOut:
    return ReimbursementOut.of(await service.reject(claim_id, body))


@router.post("/{claim_id}/pay", response_model=ReimbursementOut)
async def pay(claim_id: uuid.UUID, body: PayInput, service: ReimbursementsDep) -> ReimbursementOut:
    return ReimbursementOut.of(await service.pay(claim_id, body))
