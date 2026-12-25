"""WhatsApp Business Platform (Cloud API) calls Datadensity office makes (plan §8.3).

Only the official Business Platform: a business phone number registered in
Meta's WhatsApp Manager, with a system-user access token. Free-form messages
are allowed for 24 hours after the person last wrote; outside that window
only approved templates can be sent (D-031).
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import httpx2 as httpx

from app.core.errors import ExternalServiceError

logger = logging.getLogger(__name__)

GRAPH = "https://graph.facebook.com"

# Meta error codes that mean the token or number no longer works.
REVOKED_CODES = frozenset({190, 200, 10})
# Re-engagement: outside the 24-hour window, a template is required.
OUTSIDE_WINDOW_CODES = frozenset({131047})


class WhatsAppError(ExternalServiceError):
    def __init__(self, message: str, *, code: int | None = None, retryable: bool = False) -> None:
        super().__init__(f"WhatsApp: {message}")
        self.code = code
        self.retryable = retryable

    @property
    def revoked(self) -> bool:
        return self.code in REVOKED_CODES

    @property
    def outside_window(self) -> bool:
        return self.code in OUTSIDE_WINDOW_CODES


@dataclass(frozen=True)
class PhoneNumber:
    id: str
    display_number: str
    verified_name: str


@dataclass(frozen=True)
class Media:
    url: str
    mime_type: str
    size_bytes: int | None


class WhatsAppClient:
    def __init__(
        self, http: httpx.AsyncClient, *, version: str = "v23.0", attempts: int = 3
    ) -> None:
        self._http = http
        self._base = f"{GRAPH}/{version}"
        self._attempts = attempts

    async def phone_number(self, token: str, phone_number_id: str) -> PhoneNumber:
        body = await self._call(
            "GET",
            f"/{phone_number_id}",
            token,
            params={"fields": "display_phone_number,verified_name"},
        )
        return PhoneNumber(
            id=phone_number_id,
            display_number=body.get("display_phone_number", ""),
            verified_name=body.get("verified_name", ""),
        )

    # --- Sending ----------------------------------------------------------------------

    async def send_text(
        self, token: str, phone_number_id: str, to: str, text: str, *, reply_to: str | None = None
    ) -> str:
        payload: dict[str, Any] = {"type": "text", "text": {"body": text[:4096]}}
        if reply_to:
            payload["context"] = {"message_id": reply_to}
        return await self._send_message(token, phone_number_id, to, payload)

    async def send_buttons(
        self, token: str, phone_number_id: str, to: str, text: str, buttons: list[tuple[str, str]]
    ) -> str:
        """Interactive reply buttons (at most 3; id up to 256, title up to 20 chars)."""
        payload = {
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": text[:1024]},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": bid, "title": title[:20]}}
                        for bid, title in buttons[:3]
                    ]
                },
            },
        }
        return await self._send_message(token, phone_number_id, to, payload)

    async def send_template(
        self,
        token: str,
        phone_number_id: str,
        to: str,
        *,
        name: str,
        language: str,
        body_params: list[str],
        button_payloads: list[str],
    ) -> str:
        """An approved template; its quick-reply buttons carry our payloads."""
        components: list[dict[str, Any]] = [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": p[:1000]} for p in body_params],
            }
        ]
        for index, payload in enumerate(button_payloads):
            components.append(
                {
                    "type": "button",
                    "sub_type": "quick_reply",
                    "index": str(index),
                    "parameters": [{"type": "payload", "payload": payload}],
                }
            )
        template = {"name": name, "language": {"code": language}, "components": components}
        return await self._send_message(
            token, phone_number_id, to, {"type": "template", "template": template}
        )

    async def _send_message(
        self, token: str, phone_number_id: str, to: str, payload: dict[str, Any]
    ) -> str:
        body = await self._call(
            "POST",
            f"/{phone_number_id}/messages",
            token,
            json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
            | payload,
        )
        return body["messages"][0]["id"]

    # --- Media ------------------------------------------------------------------------

    async def media(self, token: str, media_id: str) -> Media:
        body = await self._call("GET", f"/{media_id}", token)
        size = body.get("file_size")
        return Media(
            url=body["url"],
            mime_type=body.get("mime_type", "application/octet-stream"),
            size_bytes=int(size) if size is not None else None,
        )

    async def download(self, token: str, url: str, *, max_bytes: int) -> bytes:
        res = await self._send("GET", url, token)
        if len(res.content) > max_bytes:
            raise WhatsAppError("the file is larger than allowed")
        return res.content

    # --- Transport --------------------------------------------------------------------

    async def _call(
        self,
        method: str,
        path: str,
        token: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        res = await self._send(method, f"{self._base}{path}", token, params=params, json=json)
        try:
            return res.json()
        except ValueError:
            raise WhatsAppError("invalid response", retryable=True) from None

    async def _send(
        self,
        method: str,
        url: str,
        token: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"}
        for attempt in range(self._attempts):
            try:
                res = await self._http.request(
                    method, url, params=params, json=json, headers=headers
                )
            except httpx.TransportError:
                if attempt + 1 == self._attempts:
                    raise WhatsAppError("could not reach Meta", retryable=True) from None
                await asyncio.sleep(0.5 * 2**attempt)
                continue
            if res.status_code == 429 or res.status_code >= 500:
                if attempt + 1 == self._attempts:
                    raise WhatsAppError(f"HTTP {res.status_code}", retryable=True)
                await asyncio.sleep(0.5 * 2**attempt)
                continue
            if res.status_code >= 400:
                error = _error(res)
                logger.warning(
                    "whatsapp api error", extra={"status": res.status_code, "code": error.code}
                )
                raise error
            return res
        raise WhatsAppError("could not reach Meta", retryable=True)  # pragma: no cover


def _error(res: httpx.Response) -> WhatsAppError:
    try:
        err = res.json().get("error", {})
    except ValueError:
        err = {}
    code = err.get("code")
    return WhatsAppError(
        str(err.get("message") or f"HTTP {res.status_code}"),
        code=int(code) if isinstance(code, int | str) and str(code).isdigit() else None,
    )
