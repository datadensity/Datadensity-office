"""Connections to external services: the user's Google Drive/Sheets grant
(Phase 2), and the browser flows that connect Gmail and Slack (Phase 8).

GET /integrations/gmail/connect?organization_id=[&replace=1]   Google consent for Gmail
GET /integrations/slack/connect?organization_id=   Slack app install
GET /integrations/slack/callback                   Slack redirects here
GET /integrations/xero/connect?organization_id=    Xero consent (accounting, Phase 10)
GET /integrations/xero/callback                    Xero redirects here
"""

import logging
import uuid
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.api.cookies import set_oauth_state_cookie
from app.api.deps import (
    AccountingSetupDep,
    AuthServiceDep,
    ChannelSetupDep,
    CredentialServiceDep,
    CurrentUserDep,
    OptionalUserDep,
    SettingsDep,
)
from app.api.schemas.integrations import GoogleConnectionOut
from app.core.errors import AppError
from app.services.auth_service import safe_next_path

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("/google", response_model=GoogleConnectionOut)
async def google_status(
    user: CurrentUserDep, credentials: CredentialServiceDep
) -> GoogleConnectionOut:
    conn = await credentials.status(user)
    return GoogleConnectionOut(
        connected=conn.connected,
        google_email=conn.google_email,
        scopes=list(conn.scopes),
        connected_at=conn.connected_at,
    )


@router.get("/google/connect", status_code=status.HTTP_302_FOUND)
async def google_connect(
    user: OptionalUserDep,
    auth: AuthServiceDep,
    settings: SettingsDep,
    next: Annotated[str | None, Query(description="Frontend path to return to")] = None,
) -> RedirectResponse:
    """Start the Drive/Sheets grant (browser navigation): redirects to Google."""
    if user is None:
        query = urlencode({"next": "/integrations"})
        return RedirectResponse(f"{settings.frontend_url}/login?{query}", status_code=302)
    start = auth.start_google_connect(user, next)
    response = RedirectResponse(start.authorization_url, status_code=status.HTTP_302_FOUND)
    set_oauth_state_cookie(response, settings, start.state_cookie)
    return response


@router.delete("/google", status_code=status.HTTP_204_NO_CONTENT)
async def google_disconnect(
    request: Request, user: CurrentUserDep, credentials: CredentialServiceDep
) -> Response:
    """Revokes the grant at Google and deletes the stored token."""
    await credentials.disconnect(user)
    request.app.state.google_workspace.tokens.invalidate(user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _login(settings: SettingsDep) -> RedirectResponse:
    query = urlencode({"next": "/integrations"})
    return RedirectResponse(f"{settings.frontend_url}/login?{query}", status_code=302)


@router.get("/gmail/connect", status_code=status.HTTP_302_FOUND)
async def gmail_connect(
    organization_id: uuid.UUID,
    user: OptionalUserDep,
    auth: AuthServiceDep,
    setup: ChannelSetupDep,
    settings: SettingsDep,
    next: Annotated[str | None, Query(description="Frontend path to return to")] = None,
    replace: Annotated[
        bool, Query(description="Confirmed: replace a mailbox someone else connected")
    ] = False,
) -> RedirectResponse:
    """Start the read-only Gmail grant; finished by /auth/google/callback."""
    if user is None:
        return _login(settings)
    try:  # refuse before Google's consent screen, not only after it
        await setup.check_gmail_replace(user, organization_id, replace=replace)
    except AppError as exc:
        back = safe_next_path(next, "/integrations")
        query = urlencode({"error": exc.code})
        return RedirectResponse(f"{settings.frontend_url}{back}?{query}", status_code=302)
    start = auth.start_gmail_connect(user, organization_id, next)
    response = RedirectResponse(start.authorization_url, status_code=status.HTTP_302_FOUND)
    set_oauth_state_cookie(response, settings, start.state_cookie)
    return response


@router.get("/slack/connect", status_code=status.HTTP_302_FOUND)
async def slack_connect(
    organization_id: uuid.UUID,
    user: OptionalUserDep,
    setup: ChannelSetupDep,
    settings: SettingsDep,
    next: Annotated[str | None, Query(description="Frontend path to return to")] = None,
) -> RedirectResponse:
    if user is None:
        return _login(settings)
    back = safe_next_path(next, "/integrations")
    try:
        start = await setup.start_slack(user, organization_id, back)
    except AppError as exc:
        query = urlencode({"error": exc.code})
        return RedirectResponse(f"{settings.frontend_url}{back}?{query}", status_code=302)
    return RedirectResponse(start.url, status_code=status.HTTP_302_FOUND)


@router.get("/slack/callback", status_code=status.HTTP_302_FOUND, include_in_schema=False)
async def slack_callback(
    user: OptionalUserDep,
    setup: ChannelSetupDep,
    settings: SettingsDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    def back(path: str, **params: str) -> RedirectResponse:
        query = ("?" + urlencode(params)) if params else ""
        return RedirectResponse(f"{settings.frontend_url}{path}{query}", status_code=302)

    try:
        org_id, user_id, next_path = setup.read_slack_state(state)
    except AppError:
        return back("/integrations", error="slack_state")
    if error or not code:
        return back(next_path, error="slack_denied" if error == "access_denied" else "slack_failed")
    if user is None or user.id != user_id:
        return back(next_path, error="session_required")
    try:
        await setup.finish_slack(user, org_id, code)
    except AppError as exc:
        logger.warning("slack install failed", extra={"reason": exc.message})
        return back(next_path, error="slack_failed")
    return back(next_path, connected="slack")


@router.get("/xero/connect", status_code=status.HTTP_302_FOUND)
async def xero_connect(
    organization_id: uuid.UUID,
    user: OptionalUserDep,
    setup: AccountingSetupDep,
    settings: SettingsDep,
    next: Annotated[str | None, Query(description="Frontend path to return to")] = None,
) -> RedirectResponse:
    if user is None:
        return _login(settings)
    back = safe_next_path(next, "/integrations")
    try:
        url = await setup.start(user, organization_id, back)
    except AppError as exc:
        query = urlencode({"error": f"xero_{exc.code}"})
        return RedirectResponse(f"{settings.frontend_url}{back}?{query}", status_code=302)
    return RedirectResponse(url, status_code=status.HTTP_302_FOUND)


@router.get("/xero/callback", status_code=status.HTTP_302_FOUND, include_in_schema=False)
async def xero_callback(
    user: OptionalUserDep,
    setup: AccountingSetupDep,
    settings: SettingsDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    def back(path: str, **params: str) -> RedirectResponse:
        query = ("?" + urlencode(params)) if params else ""
        return RedirectResponse(f"{settings.frontend_url}{path}{query}", status_code=302)

    try:
        org_id, user_id, next_path = setup.read_state(state)
    except AppError:
        return back("/integrations", error="xero_state")
    if error or not code:
        return back(next_path, error="xero_denied" if error == "access_denied" else "xero_failed")
    if user is None or user.id != user_id:
        return back(next_path, error="session_required")
    try:
        await setup.finish(user, org_id, code)
    except AppError as exc:
        logger.warning("xero connect failed", extra={"reason": exc.message})
        code_ = exc.code if exc.code == "accounting_tenant_in_use" else "xero_failed"
        return back(next_path, error=code_)
    return back(next_path, connected="xero")
