"""Webhooks from Slack and Meta (WhatsApp). Public endpoints: every request
is authenticated by its signature over the raw body before anything is read.

POST /webhooks/slack/events          Events API (DMs, mentions); url_verification
POST /webhooks/slack/interactions    buttons and dialogs
GET  /webhooks/whatsapp              Meta's subscription check (verify token)
POST /webhooks/whatsapp              messages and delivery statuses
"""

import json
import logging
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse

from app.api.deps import SettingsDep, WebhooksDep
from app.core.errors import AuthenticationError, NotFoundError
from app.integrations.signatures import meta_signature_valid, slack_signature_valid

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"], include_in_schema=False)

MAX_BODY = 1024 * 1024


async def _body(request: Request) -> bytes:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise AuthenticationError("Payload too large")
    return body


def _slack_verified(request: Request, body: bytes, settings: Any) -> None:
    if not settings.slack_enabled:
        raise NotFoundError("Slack is not configured")
    if not slack_signature_valid(
        settings.slack_signing_secret.get_secret_value(),
        timestamp=request.headers.get("x-slack-request-timestamp"),
        body=body,
        signature=request.headers.get("x-slack-signature"),
    ):
        logger.warning("slack webhook with a bad signature")
        raise AuthenticationError("Invalid signature")


@router.post("/slack/events")
async def slack_events(request: Request, settings: SettingsDep, hooks: WebhooksDep) -> Response:
    body = await _body(request)
    _slack_verified(request, body, settings)
    data = json.loads(body or b"{}")
    if data.get("type") == "url_verification":
        return JSONResponse({"challenge": data.get("challenge", "")})
    if data.get("type") == "event_callback":
        await hooks.slack_event(data)
    return Response(status_code=status.HTTP_200_OK)


@router.post("/slack/interactions")
async def slack_interactions(
    request: Request, settings: SettingsDep, hooks: WebhooksDep
) -> Response:
    body = await _body(request)
    _slack_verified(request, body, settings)
    raw = parse_qs(body.decode()).get("payload", ["{}"])[0]
    await hooks.slack_interaction(json.loads(raw))
    # An empty 200 acknowledges the click, or closes the dialog after a submission.
    return Response(status_code=status.HTTP_200_OK)


@router.get("/whatsapp")
async def whatsapp_verify(
    settings: SettingsDep,
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> Response:
    expected = settings.whatsapp_verify_token.get_secret_value()
    if settings.whatsapp_enabled and mode == "subscribe" and token and token == expected:
        return PlainTextResponse(challenge or "")
    return Response(status_code=status.HTTP_403_FORBIDDEN)


@router.post("/whatsapp")
async def whatsapp_events(request: Request, settings: SettingsDep, hooks: WebhooksDep) -> Response:
    if not settings.whatsapp_enabled:
        raise NotFoundError("WhatsApp is not configured")
    body = await _body(request)
    if not meta_signature_valid(
        settings.whatsapp_app_secret.get_secret_value(),
        body=body,
        header=request.headers.get("x-hub-signature-256"),
    ):
        logger.warning("whatsapp webhook with a bad signature")
        raise AuthenticationError("Invalid signature")
    data = json.loads(body or b"{}")
    if data.get("object") == "whatsapp_business_account":
        await hooks.whatsapp(data)
    return Response(status_code=status.HTTP_200_OK)
