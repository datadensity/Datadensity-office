"""The employee portal (D-049). Employees sign in with their employee code and
PIN; the session cookie is scoped to /portal and reaches nothing else.

POST   /portal/session                         sign in {code, pin}
DELETE /portal/session                         sign out
GET    /portal/me                              who is signed in
POST   /portal/pin                             change PIN {current_pin, new_pin}
GET    /portal/id-card | /portal/joining-letter | /portal/relieving-letter (after an exit)
GET    /portal/reimbursements                  my claims
POST   /portal/reimbursements                  multipart: `data` (JSON) + optional `receipt`
POST   /portal/reimbursements/{id}/withdraw
GET    /portal/reimbursements/{id}/receipt
GET    /portal/payslips                        my payslips of paid months (D-051)
GET    /portal/payslips/{id}/pdf
GET    /portal/pin-reset/{token}               public: whose PIN a reset link is for
POST   /portal/pin-reset/{token}               public: set the new PIN {pin}
"""

import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status
from pydantic import ValidationError

from app.api.cookies import PORTAL_COOKIE, clear_portal_cookie, set_portal_cookie
from app.api.deps import SettingsDep
from app.api.params import IdempotencyKey
from app.api.schemas.hr import (
    PinChange,
    PinResetInfoOut,
    PinSet,
    PortalClaimOut,
    PortalMeOut,
    PortalSessionOut,
    PortalSignIn,
    WithdrawIn,
)
from app.api.schemas.payroll import PortalPayslipOut
from app.core.config import Settings
from app.core.errors import AuthenticationError, DomainValidationError, NotFoundError
from app.core.rate_limit import RateLimit
from app.db.base import utc_now
from app.db.models import User
from app.hr import id_card, joining_letter, payslip, relieving_letter, rules
from app.services.hr.documents import (
    MAX_PHOTO_BYTES,
    card_details,
    legal_name,
    letter_details,
    payslip_details,
    relieving_details,
)
from app.services.hr.handle import HrHandle, HrUnavailable
from app.services.hr.inputs import ClaimInput
from app.services.hr.payroll import employee_payslips
from app.services.hr.portal import (
    INVALID_RESET,
    SESSION_TTL,
    InvalidResetLink,
    PortalAuth,
    PortalIdentity,
)
from app.services.hr.reimbursements import MAX_RECEIPT_BYTES, EmployeeClaims, Receipt

router = APIRouter(prefix="/portal", tags=["portal"])

TOKEN = r"^[A-Za-z0-9_-]{20,100}$"


def _auth(request: Request) -> PortalAuth:
    return PortalAuth(request.app.state.session_factory)


async def portal_identity(request: Request) -> PortalIdentity:
    return await _auth(request).identify(request.cookies.get(PORTAL_COOKIE))


Who = Annotated[PortalIdentity, Depends(portal_identity)]


@asynccontextmanager
async def _hr(request: Request, who: PortalIdentity) -> AsyncIterator[HrHandle]:
    try:
        async with request.app.state.runtime.open_hr(
            who.organization_id, f"employee:{who.employee_code}"
        ) as h:
            yield h
    except HrUnavailable:
        raise AuthenticationError("The portal is not available. Ask HR.") from None


def _private(settings: Settings) -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "frame-ancestors " + " ".join(settings.cors_origins),
    }


def _pin(value: str) -> str:
    try:
        return rules.pin(value)
    except ValueError as exc:
        raise DomainValidationError(str(exc), details={"fields": {"pin": str(exc)}}) from None


# --- Session ----------------------------------------------------------------------------


@router.post(
    "/session",
    response_model=PortalSessionOut,
    dependencies=[RateLimit("portal-sign-in", per_minute=10, by="ip")],
)
async def sign_in(
    body: PortalSignIn, request: Request, response: Response, settings: SettingsDep
) -> PortalSessionOut:
    made = await _auth(request).sign_in(
        body.code, body.pin, user_agent=request.headers.get("user-agent")
    )
    set_portal_cookie(response, settings, made.token, int(SESSION_TTL.total_seconds()))
    return PortalSessionOut(expires_at=made.expires_at)


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def sign_out(request: Request, settings: SettingsDep) -> Response:
    await _auth(request).sign_out(request.cookies.get(PORTAL_COOKIE))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_portal_cookie(response, settings)
    return response


@router.get("/me", response_model=PortalMeOut)
async def me(request: Request, who: Who) -> PortalMeOut:
    async with _hr(request, who) as h:
        employee = await EmployeeClaims(h.ctx, h.files, who.employee_id).employee()
        return PortalMeOut.of(legal_name(h.org), employee, h.ctx.base_currency, h.ctx.today())


@router.post(
    "/pin",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[RateLimit("portal-pin", per_minute=10, by="ip")],
)
async def change_pin(body: PinChange, request: Request, who: Who) -> Response:
    await _auth(request).change_pin(who, body.current_pin, _pin(body.new_pin))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Documents ------------------------------------------------------------------------------


@router.get("/id-card")
async def my_id_card(
    request: Request, who: Who, settings: SettingsDep, download: bool = False
) -> Response:
    async with _hr(request, who) as h:
        e = await EmployeeClaims(h.ctx, h.files, who.employee_id).employee()
        photo = (
            await h.files.get(e.photo_file_id, max_bytes=MAX_PHOTO_BYTES)
            if e.photo_file_id
            else None
        )
        png = id_card.render(card_details(h.org, e), photo)
    name = quote(f"E-ID {e.employee_code}.png")
    disposition = "attachment" if download else "inline"
    return Response(
        png,
        media_type="image/png",
        headers={
            **_private(settings),
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{name}",
        },
    )


@router.get("/joining-letter")
async def my_joining_letter(request: Request, who: Who, settings: SettingsDep) -> Response:
    async with _hr(request, who) as h:
        e = await EmployeeClaims(h.ctx, h.files, who.employee_id).employee()
        owner = await h.db.get(User, h.org.owner_user_id)
        issued = (e.onboarded_at or utc_now()).date()
        pdf = joining_letter.render(
            letter_details(h.org, e, owner.name if owner else None, issued_on=issued)
        )
    name = quote(f"Joining letter {e.employee_code}.pdf")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            **_private(settings),
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
        },
    )


@router.get("/relieving-letter")
async def my_relieving_letter(request: Request, who: Who, settings: SettingsDep) -> Response:
    async with _hr(request, who) as h:
        e = await EmployeeClaims(h.ctx, h.files, who.employee_id).employee()
        me = PortalMeOut.of(legal_name(h.org), e, h.ctx.base_currency, h.ctx.today())
        if not me.has_relieving_letter:
            raise NotFoundError("Your relieving letter is ready after your last working day.")
        owner = await h.db.get(User, h.org.owner_user_id)
        pdf = relieving_letter.render(relieving_details(h.org, e, owner.name if owner else None))
    name = quote(f"Relieving letter {e.employee_code}.pdf")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            **_private(settings),
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
        },
    )


# --- Reimbursements ---------------------------------------------------------------------


@router.get("/reimbursements", response_model=list[PortalClaimOut])
async def my_claims(request: Request, who: Who) -> list[PortalClaimOut]:
    async with _hr(request, who) as h:
        claims = EmployeeClaims(h.ctx, h.files, who.employee_id)
        await claims.employee()
        return [PortalClaimOut.of(v) for v in await claims.list()]


@router.post(
    "/reimbursements",
    response_model=PortalClaimOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[RateLimit("portal-claim", per_minute=10, by="ip")],
)
async def claim(
    request: Request,
    who: Who,
    data: Annotated[str, Form(max_length=5_000)],
    idempotency_key: IdempotencyKey = None,
    receipt: Annotated[UploadFile | None, File()] = None,
) -> PortalClaimOut:
    try:
        form = ClaimInput.model_validate_json(data)
    except ValidationError as exc:
        fields = {
            ".".join(str(p) for p in e["loc"]) or "form": e["msg"].removeprefix("Value error, ")
            for e in exc.errors()
        }
        raise DomainValidationError(
            "Some details need attention: " + "; ".join(fields.values()),
            details={"fields": fields},
        ) from None
    upload = None
    if receipt is not None:
        upload = Receipt(await receipt.read(MAX_RECEIPT_BYTES + 1), receipt.filename)
    async with _hr(request, who) as h:
        view = await EmployeeClaims(h.ctx, h.files, who.employee_id).submit(
            form,
            upload,
            idempotency_key=f"{who.employee_id}:{idempotency_key}" if idempotency_key else None,
        )
        return PortalClaimOut.of(view)


@router.post("/reimbursements/{claim_id}/withdraw", response_model=PortalClaimOut)
async def withdraw(
    claim_id: uuid.UUID, body: WithdrawIn, request: Request, who: Who
) -> PortalClaimOut:
    async with _hr(request, who) as h:
        claims = EmployeeClaims(h.ctx, h.files, who.employee_id)
        await claims.employee()
        return PortalClaimOut.of(await claims.withdraw(claim_id, body.version))


@router.get("/reimbursements/{claim_id}/receipt")
async def my_receipt(
    claim_id: uuid.UUID, request: Request, who: Who, settings: SettingsDep
) -> Response:
    async with _hr(request, who) as h:
        content, mime = await EmployeeClaims(h.ctx, h.files, who.employee_id).receipt(claim_id)
    return Response(
        content,
        media_type=mime,
        headers={**_private(settings), "Content-Disposition": "inline; filename=receipt"},
    )


# --- Payslips (D-051) -----------------------------------------------------------------------


@router.get("/payslips", response_model=list[PortalPayslipOut])
async def my_payslips(request: Request, who: Who) -> list[PortalPayslipOut]:
    async with _hr(request, who) as h:
        await EmployeeClaims(h.ctx, h.files, who.employee_id).employee()
        return [PortalPayslipOut.of(s) for s in await employee_payslips(h.ctx, who.employee_id)]


@router.get("/payslips/{payslip_id}/pdf")
async def my_payslip(
    payslip_id: uuid.UUID, request: Request, who: Who, settings: SettingsDep
) -> Response:
    async with _hr(request, who) as h:
        e = await EmployeeClaims(h.ctx, h.files, who.employee_id).employee()
        found = [s for s in await employee_payslips(h.ctx, who.employee_id) if s.id == payslip_id]
        if not found:
            raise NotFoundError("No such payslip.")
        slip = found[0]
        pdf = payslip.render(payslip_details(h.org, slip, e, h.ctx.base_currency))
    name = quote(f"Payslip {slip.month} {slip.employee_code}.pdf")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            **_private(settings),
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
        },
    )


# --- PIN reset links (public: the token is the credential) --------------------------------


def _check_token(token: str) -> None:
    if not re.fullmatch(TOKEN, token):
        raise InvalidResetLink(INVALID_RESET)


@router.get(
    "/pin-reset/{token}",
    response_model=PinResetInfoOut,
    dependencies=[RateLimit("portal-reset-open", per_minute=30, by="ip")],
)
async def reset_info(token: str, request: Request) -> PinResetInfoOut:
    _check_token(token)
    target = await _auth(request).reset_target(token)
    try:
        async with request.app.state.runtime.open_hr(target.organization_id, "system:hr") as h:
            employee = await h.ctx.employees.get(h.org.id, target.employee_id)
            return PinResetInfoOut(
                organization=legal_name(h.org),
                name=employee.name,
                employee_code=target.employee_code,
            )
    except HrUnavailable:
        raise InvalidResetLink(INVALID_RESET) from None


@router.post(
    "/pin-reset/{token}",
    response_model=PinResetInfoOut,
    dependencies=[RateLimit("portal-reset-set", per_minute=10, by="ip")],
)
async def reset_pin(token: str, body: PinSet, request: Request) -> PinResetInfoOut:
    _check_token(token)
    info = await reset_info(token, request)
    await _auth(request).reset_pin(token, _pin(body.pin))
    return info
