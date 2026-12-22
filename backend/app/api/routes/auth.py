"""Sign-in with Google, the current user, and sign-out.

The two OAuth endpoints are browser navigations, not API calls: they answer with
redirects, and report failures by redirecting to the frontend with ?error=<code>.
"""

import logging
import uuid
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.api.cookies import (
    OAUTH_STATE_COOKIE,
    clear_oauth_state_cookie,
    clear_session_cookie,
    set_oauth_state_cookie,
    set_session_cookie,
)
from app.api.deps import (
    AuthServiceDep,
    ChannelSetupDep,
    CurrentUserDep,
    OptionalUserDep,
    OrganizationServiceDep,
    SessionServiceDep,
    SessionTokenDep,
    SettingsDep,
)
from app.api.schemas.organizations import OrganizationOut
from app.api.schemas.users import MeOut, SessionOut, UserOut
from app.core.errors import AppError
from app.core.rate_limit import RateLimit
from app.services.auth_service import OAuthError, OAuthErrorCode, OAuthPurpose, error_page

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


@router.get(
    "/google/login",
    status_code=status.HTTP_302_FOUND,
    dependencies=[RateLimit("sign-in", per_minute=20, by="ip")],
)
async def google_login(
    auth: AuthServiceDep,
    settings: SettingsDep,
    next: Annotated[str | None, Query(description="Frontend path to return to")] = None,
) -> RedirectResponse:
    """Start sign-in: redirects the browser to Google."""
    start = auth.start_login(next)
    response = RedirectResponse(start.authorization_url, status_code=status.HTTP_302_FOUND)
    set_oauth_state_cookie(response, settings, start.state_cookie)
    return response


@router.get(
    "/google/callback",
    status_code=status.HTTP_302_FOUND,
    include_in_schema=False,
    dependencies=[RateLimit("sign-in-callback", per_minute=20, by="ip")],
)
async def google_callback(
    request: Request,
    auth: AuthServiceDep,
    channels: ChannelSetupDep,
    settings: SettingsDep,
    session_user: OptionalUserDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Google redirects here after the user consents (or cancels)."""

    def to_frontend(path: str, **params: str) -> RedirectResponse:
        query = (("&" if "?" in path else "?") + urlencode(params)) if params else ""
        response = RedirectResponse(f"{settings.frontend_url}{path}{query}", status_code=302)
        clear_oauth_state_cookie(response, settings)
        return response

    try:
        flow = auth.read_state(request.cookies.get(OAUTH_STATE_COOKIE), state)
    except OAuthError as exc:
        return to_frontend(error_page(None), error=exc.code.value)

    try:
        result = await auth.complete(
            flow,
            code=code,
            error=error,
            session_user=session_user,
            user_agent=request.headers.get("user-agent"),
        )
    except OAuthError as exc:
        if exc.code != OAuthErrorCode.ACCESS_DENIED:
            logger.warning("oauth flow failed", extra={"code": exc.code.value})
        return to_frontend(error_page(flow), error=exc.code.value)

    if flow.purpose == OAuthPurpose.CONNECT_GMAIL and session_user and flow.organization_id:
        try:
            await channels.connect_gmail(
                session_user, flow.organization_id, result.google_email or session_user.email
            )
        except AppError as exc:
            logger.warning("gmail connection failed", extra={"reason": exc.message})
            return to_frontend(flow.next_path, error=exc.code)
        return to_frontend(flow.next_path, connected="gmail")

    response = to_frontend(result.redirect_path)
    if result.session_token:
        set_session_cookie(response, settings, result.session_token)
    return response


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUserDep, organizations: OrganizationServiceDep) -> MeOut:
    memberships = await organizations.list_for_user(user)
    return MeOut(
        user=UserOut.model_validate(user),
        organizations=[OrganizationOut.from_membership(m) for m in memberships],
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    token: SessionTokenDep, sessions: SessionServiceDep, settings: SettingsDep
) -> Response:
    if token:
        await sessions.revoke(token)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookie(response, settings)
    return response


# --- Your sessions (signed-in browsers) --------------------------------------------------


@router.get("/sessions", response_model=list[SessionOut])
async def my_sessions(
    user: CurrentUserDep, token: SessionTokenDep, sessions: SessionServiceDep
) -> list[SessionOut]:
    current = await sessions.current(token) if token else None
    return [
        SessionOut.of(s, current=current is not None and s.id == current.id)
        for s in await sessions.list_for(user)
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def end_session(
    session_id: uuid.UUID, user: CurrentUserDep, sessions: SessionServiceDep
) -> Response:
    await sessions.revoke_one(user, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sessions/sign-out-others")
async def sign_out_others(
    user: CurrentUserDep, token: SessionTokenDep, sessions: SessionServiceDep
) -> dict[str, int]:
    """Ends every session of yours except this browser's."""
    assert token is not None  # CurrentUserDep needs one
    return {"ended": await sessions.revoke_others(user, token)}
