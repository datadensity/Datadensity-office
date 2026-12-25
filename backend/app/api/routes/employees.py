"""Employees, for owners and admins (D-048), with exits (D-050).

GET   /organizations/{id}/employees
POST  /organizations/{id}/employees                       Idempotency-Key → employee + link,
                                                          the link emailed to them (D-053)
GET   /organizations/{id}/employees/{eid}
PUT   /organizations/{id}/employees/{eid}
POST  /organizations/{id}/employees/{eid}/link            a new 24-hour onboarding link, emailed
POST  /organizations/{id}/employees/{eid}/welcome         send the welcome email again
GET   /organizations/{id}/employees/{eid}/files/{kind}    photo | aadhaar_front | aadhaar_back | pan
GET   /organizations/{id}/employees/{eid}/id-card         PNG
GET   /organizations/{id}/employees/{eid}/joining-letter  PDF
POST  /organizations/{id}/employees/{eid}/exit            record or change an exit
POST  /organizations/{id}/employees/{eid}/exit/cancel     while they are still leaving
POST  /organizations/{id}/employees/{eid}/relieving       send the relieving letter again
GET   /organizations/{id}/employees/{eid}/relieving-letter  PDF
GET   /organizations/{id}/hr/settings
PUT   /organizations/{id}/hr/settings
"""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.deps import (
    CurrentUserDep,
    DbDep,
    OrganizationServiceDep,
    SettingsDep,
    SpreadsheetServiceDep,
)
from app.api.params import IdempotencyKey
from app.api.schemas.hr import (
    EmployeeCreatedOut,
    EmployeeOut,
    EmployeeUpdateIn,
    HrSettingsOut,
    LinkOut,
)
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.hr.profile import HrProfile
from app.services.hr.employees import EmployeeService
from app.services.hr.files import UPLOADED, EmployeeFiles, FileKind
from app.services.hr.inputs import EmployeeCreate, EmployeeUpdate, ExitInput, VersionInput

router = APIRouter(prefix="/organizations/{organization_id}", tags=["hr"])


def _private(settings: Settings) -> dict[str, str]:
    """Personal documents: never cached or sniffed, and only our own pages may
    frame them. (No default-src: it can break the browser's PDF viewer.)"""
    return {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "frame-ancestors " + " ".join(settings.cors_origins),
    }


async def get_employees(
    request: Request,
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    db: DbDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> EmployeeService:
    membership = await orgs.get_membership(user, organization_id)
    org = membership.organization
    state = request.app.state
    files = (
        EmployeeFiles(state.google_workspace.drive(org.owner_user_id), org.id, org.drive_folder_id)
        if org.drive_folder_id
        else None
    )
    return EmployeeService(
        spreadsheets.finance_context(membership, actor=f"user:{user.email}"),
        db,
        org,
        files,
        state.job_queue,
        frontend_url=state.settings.frontend_url,
        user_id=user.id,
        api=state.google_workspace.api,
    )


EmployeesDep = Annotated[EmployeeService, Depends(get_employees)]


@router.get("/employees", response_model=list[EmployeeOut])
async def list_employees(employees: EmployeesDep) -> list[EmployeeOut]:
    return [EmployeeOut.of(v) for v in await employees.list()]


@router.post("/employees", response_model=EmployeeCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_employee(
    body: EmployeeCreate, employees: EmployeesDep, idempotency_key: IdempotencyKey = None
) -> EmployeeCreatedOut:
    view, link = await employees.create(body, idempotency_key=idempotency_key)
    return EmployeeCreatedOut(employee=EmployeeOut.of(view), link=LinkOut.of(link))


@router.get("/employees/{employee_id}", response_model=EmployeeOut)
async def get_employee(employee_id: uuid.UUID, employees: EmployeesDep) -> EmployeeOut:
    return EmployeeOut.of(await employees.get(employee_id))


@router.put("/employees/{employee_id}", response_model=EmployeeOut)
async def update_employee(
    employee_id: uuid.UUID, body: EmployeeUpdateIn, employees: EmployeesDep
) -> EmployeeOut:
    data = EmployeeUpdate.model_validate(body.model_dump(exclude={"version"}))
    return EmployeeOut.of(await employees.update(employee_id, data, version=body.version))


@router.post("/employees/{employee_id}/link", response_model=LinkOut)
async def new_link(employee_id: uuid.UUID, employees: EmployeesDep) -> LinkOut:
    return LinkOut.of(await employees.new_link(employee_id))


@router.post("/employees/{employee_id}/pin-reset", response_model=LinkOut)
async def pin_reset_link(employee_id: uuid.UUID, employees: EmployeesDep) -> LinkOut:
    return LinkOut.of(await employees.pin_reset_link(employee_id))


@router.post("/employees/{employee_id}/welcome", response_model=EmployeeOut)
async def resend_welcome(employee_id: uuid.UUID, employees: EmployeesDep) -> EmployeeOut:
    return EmployeeOut.of(await employees.resend_welcome(employee_id))


@router.get("/employees/{employee_id}/files/{kind}")
async def employee_file(
    employee_id: uuid.UUID, kind: FileKind, employees: EmployeesDep, settings: SettingsDep
) -> Response:
    if kind not in UPLOADED:
        raise NotFoundError("No such file.")
    content, mime_type = await employees.file(employee_id, kind)
    return Response(
        content,
        media_type=mime_type,
        headers={**_private(settings), "Content-Disposition": f"inline; filename={kind.value}"},
    )


@router.get("/employees/{employee_id}/id-card")
async def id_card(
    employee_id: uuid.UUID, employees: EmployeesDep, settings: SettingsDep, download: bool = False
) -> Response:
    view = await employees.get(employee_id)
    name = quote(f"E-ID {view.employee.employee_code}.png")
    disposition = "attachment" if download else "inline"
    return Response(
        await employees.id_card(employee_id),
        media_type="image/png",
        headers={
            **_private(settings),
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{name}",
        },
    )


@router.get("/employees/{employee_id}/joining-letter")
async def joining_letter(employee_id: uuid.UUID, employees: EmployeesDep) -> Response:
    view = await employees.get(employee_id)
    name = quote(f"Joining letter {view.employee.employee_code}.pdf")
    return Response(
        await employees.joining_letter(employee_id),
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
        },
    )


@router.post("/employees/{employee_id}/exit", response_model=EmployeeOut)
async def record_exit(
    employee_id: uuid.UUID, body: ExitInput, employees: EmployeesDep
) -> EmployeeOut:
    return EmployeeOut.of(await employees.record_exit(employee_id, body))


@router.post("/employees/{employee_id}/exit/cancel", response_model=EmployeeOut)
async def cancel_exit(
    employee_id: uuid.UUID, body: VersionInput, employees: EmployeesDep
) -> EmployeeOut:
    return EmployeeOut.of(await employees.cancel_exit(employee_id, version=body.version))


@router.post("/employees/{employee_id}/relieving", response_model=EmployeeOut)
async def resend_relieving(employee_id: uuid.UUID, employees: EmployeesDep) -> EmployeeOut:
    return EmployeeOut.of(await employees.resend_relieving(employee_id))


@router.get("/employees/{employee_id}/relieving-letter")
async def relieving_letter(employee_id: uuid.UUID, employees: EmployeesDep) -> Response:
    view = await employees.get(employee_id)
    name = quote(f"Relieving letter {view.employee.employee_code}.pdf")
    return Response(
        await employees.relieving_letter(employee_id),
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
        },
    )


@router.get("/hr/settings", response_model=HrSettingsOut)
async def hr_settings(employees: EmployeesDep) -> HrSettingsOut:
    return HrSettingsOut.of(await employees.settings())


@router.put("/hr/settings", response_model=HrSettingsOut)
async def save_hr_settings(body: HrProfile, employees: EmployeesDep) -> HrSettingsOut:
    return HrSettingsOut.of(await employees.save_settings(body))
