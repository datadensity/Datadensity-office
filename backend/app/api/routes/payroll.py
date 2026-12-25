"""Payroll, for owners and admins (D-051).

GET    /organizations/{id}/payroll                          runs, newest first
POST   /organizations/{id}/payroll                          {month: "2026-04"}: a draft
GET    /organizations/{id}/payroll/{rid}                    the run with its payslips
DELETE /organizations/{id}/payroll/{rid}?version=           a draft only
POST   /organizations/{id}/payroll/{rid}/refresh            {version}: work the draft out again
PATCH  /organizations/{id}/payroll/{rid}/payslips/{pid}     unpaid days, additions, TDS decision
POST   /organizations/{id}/payroll/{rid}/approve            {version, note?}
POST   /organizations/{id}/payroll/{rid}/pay                {version, account_id?, payment_date?,
                                                             reference?}
POST   /organizations/{id}/payroll/{rid}/challan            {version, bsr_code, challan_serial,
                                                             deposit_date, amount, account_id?}
GET    /organizations/{id}/payroll/payslips/{pid}/pdf
POST   /organizations/{id}/payroll/payslips/{pid}/resend
GET    /organizations/{id}/payroll/register?tax_year=       TDS held / not held, by month
PUT    /organizations/{id}/payroll/opening/{employee_id}    {version, tax_year, gross, tds}
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel

from app.api.deps import (
    CurrentUserDep,
    OrganizationServiceDep,
    SettingsDep,
    SpreadsheetServiceDep,
)
from app.api.schemas.payroll import PayslipOut, RegisterOut, RunDetailOut, RunOut
from app.db.models import Organization
from app.hr import payslip as payslip_pdf
from app.hr.profile import hr_profile
from app.payroll.pay import Month
from app.services.hr.documents import payslip_details
from app.services.hr.inputs import (
    ChallanInput,
    NewRunInput,
    OpeningInput,
    PayInput,
    PayslipInput,
    RunApproveInput,
    VersionInput,
)
from app.services.hr.payroll import PayrollService

router = APIRouter(prefix="/organizations/{organization_id}/payroll", tags=["hr"])


@dataclass(frozen=True)
class Payroll:
    service: PayrollService
    org: Organization


async def get_payroll(
    request: Request,
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> Payroll:
    membership = await orgs.get_membership(user, organization_id)
    org = membership.organization
    service = PayrollService(
        spreadsheets.finance_context(membership, actor=f"user:{user.email}"),
        request.app.state.job_queue,
        hr_profile(org.hr_profile),
        acted_by=user.email,
    )
    return Payroll(service, org)


PayrollDep = Annotated[Payroll, Depends(get_payroll)]


class OpeningOut(BaseModel):
    employee_id: uuid.UUID
    version: int
    opening_tax_year: int | None
    opening_gross: Decimal | None
    opening_tds: Decimal | None


@router.get("", response_model=list[RunOut])
async def list_runs(p: PayrollDep) -> list[RunOut]:
    return [RunOut.of(r) for r in await p.service.list()]


@router.post("", response_model=RunDetailOut, status_code=status.HTTP_201_CREATED)
async def create_run(body: NewRunInput, p: PayrollDep) -> RunDetailOut:
    return RunDetailOut.of(await p.service.create(body.month))


@router.get("/register", response_model=RegisterOut)
async def register(p: PayrollDep, tax_year: int | None = None) -> RegisterOut:
    year = tax_year if tax_year is not None else Month.of(p.service.today()).tax_year
    return RegisterOut.of(await p.service.register(year), p.org.base_currency)


@router.put("/opening/{employee_id}", response_model=OpeningOut)
async def set_opening(employee_id: uuid.UUID, body: OpeningInput, p: PayrollDep) -> OpeningOut:
    e = await p.service.set_opening(employee_id, body)
    return OpeningOut(
        employee_id=e.id,
        version=e.version,
        opening_tax_year=e.opening_tax_year,
        opening_gross=e.opening_gross,
        opening_tds=e.opening_tds,
    )


@router.get("/payslips/{payslip_id}/pdf")
async def payslip_download(payslip_id: uuid.UUID, p: PayrollDep, settings: SettingsDep) -> Response:
    slip = await p.service.payslip(payslip_id)
    employee = await p.service.employee_or_none(slip.employee_id)
    pdf = payslip_pdf.render(payslip_details(p.org, slip, employee, p.org.base_currency))
    name = quote(f"Payslip {slip.month} {slip.employee_code}.pdf")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "frame-ancestors " + " ".join(settings.cors_origins),
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
        },
    )


@router.post("/payslips/{payslip_id}/resend", response_model=PayslipOut)
async def resend_payslip(payslip_id: uuid.UUID, p: PayrollDep) -> PayslipOut:
    return PayslipOut.of(await p.service.resend_payslip(payslip_id))


@router.get("/{run_id}", response_model=RunDetailOut)
async def get_run(run_id: uuid.UUID, p: PayrollDep) -> RunDetailOut:
    return RunDetailOut.of(await p.service.get(run_id))


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(run_id: uuid.UUID, version: int, p: PayrollDep) -> Response:
    await p.service.delete(run_id, version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{run_id}/refresh", response_model=RunDetailOut)
async def refresh_run(run_id: uuid.UUID, body: VersionInput, p: PayrollDep) -> RunDetailOut:
    return RunDetailOut.of(await p.service.refresh(run_id, body.version))


@router.patch("/{run_id}/payslips/{payslip_id}", response_model=RunDetailOut)
async def edit_payslip(
    run_id: uuid.UUID, payslip_id: uuid.UUID, body: PayslipInput, p: PayrollDep
) -> RunDetailOut:
    return RunDetailOut.of(await p.service.edit_payslip(run_id, payslip_id, body))


@router.post("/{run_id}/approve", response_model=RunDetailOut)
async def approve_run(run_id: uuid.UUID, body: RunApproveInput, p: PayrollDep) -> RunDetailOut:
    return RunDetailOut.of(await p.service.approve(run_id, body))


@router.post("/{run_id}/pay", response_model=RunDetailOut)
async def pay_run(run_id: uuid.UUID, body: PayInput, p: PayrollDep) -> RunDetailOut:
    return RunDetailOut.of(await p.service.pay(run_id, body))


@router.post("/{run_id}/challan", response_model=RunDetailOut)
async def record_challan(run_id: uuid.UUID, body: ChallanInput, p: PayrollDep) -> RunDetailOut:
    return RunDetailOut.of(await p.service.record_challan(run_id, body))
