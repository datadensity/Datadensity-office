"""Slack Web API calls Datadensity office makes (plan §8.2).

The bot token comes from the workspace install (OAuth v2). Slack answers HTTP
200 with {"ok": false, "error": ...} for most failures, mapped here to
SlackError; rate limits (429) and 5xx are retried a few times.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx2 as httpx

from app.core.errors import ExternalServiceError

logger = logging.getLogger(__name__)

API = "https://slack.com/api"
AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"

# Read DMs and mentions, read the files in them, reply, and find members by email.
# channels:* and groups:* are for the company memory (D-058): join and read public
# channels, and read the private ones the app is invited to.
BOT_SCOPES = (
    "app_mentions:read",
    "channels:history",
    "channels:join",
    "channels:read",
    "chat:write",
    "files:read",
    "groups:history",
    "groups:read",
    "im:history",
    "im:read",
    "im:write",
    "users:read",
    "users:read.email",
)

# Errors that mean the install is gone: reconnect, don't retry.
REVOKED = frozenset({"invalid_auth", "account_inactive", "token_revoked", "not_authed"})


class SlackError(ExternalServiceError):
    def __init__(self, error: str, *, retryable: bool = False) -> None:
        super().__init__(f"Slack: {error}")
        self.error = error
        self.retryable = retryable

    @property
    def revoked(self) -> bool:
        return self.error in REVOKED


@dataclass(frozen=True)
class SlackInstall:
    team_id: str
    team_name: str
    bot_token: str
    bot_user_id: str


@dataclass(frozen=True)
class SlackUser:
    id: str
    name: str
    email: str | None
    is_bot: bool


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    query = {
        "client_id": client_id,
        "scope": ",".join(BOT_SCOPES),
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


class SlackClient:
    def __init__(self, http: httpx.AsyncClient, *, attempts: int = 3) -> None:
        self._http = http
        self._attempts = attempts

    # --- Install ----------------------------------------------------------------------

    async def exchange_code(
        self, code: str, *, client_id: str, client_secret: str, redirect_uri: str
    ) -> SlackInstall:
        body = await self._call(
            "oauth.v2.access",
            None,
            form={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
        )
        return SlackInstall(
            team_id=body["team"]["id"],
            team_name=body["team"].get("name", ""),
            bot_token=body["access_token"],
            bot_user_id=body.get("bot_user_id", ""),
        )

    async def revoke(self, token: str) -> None:
        try:
            await self._call("auth.revoke", token, form={})
        except SlackError as exc:
            if not exc.revoked:
                raise

    # --- People -----------------------------------------------------------------------

    async def user(self, token: str, user_id: str) -> SlackUser:
        body = await self._call("users.info", token, params={"user": user_id})
        return _user(body["user"])

    async def user_by_email(self, token: str, email: str) -> SlackUser | None:
        try:
            body = await self._call("users.lookupByEmail", token, params={"email": email})
        except SlackError as exc:
            if exc.error == "users_not_found":
                return None
            raise
        return _user(body["user"])

    # --- Channels and their past (company memory, D-058) ------------------------------

    async def workspace_url(self, token: str) -> str:
        """The workspace's address, e.g. https://acme.slack.com/ (links to messages)."""
        return str((await self._call("auth.test", token)).get("url") or "")

    async def channels(self, token: str) -> list[dict[str, Any]]:
        """Public channels, and the private ones the app is in."""
        found: list[dict[str, Any]] = []
        cursor = ""
        while True:
            params = {"types": "public_channel,private_channel", "limit": "200"}
            if cursor:
                params["cursor"] = cursor
            body = await self._call("conversations.list", token, params=params)
            found += body.get("channels", [])
            cursor = _next(body)
            if not cursor:
                return found

    async def channel_name(self, token: str, channel: str) -> str:
        body = await self._call("conversations.info", token, params={"channel": channel})
        return str(body["channel"].get("name") or channel)

    async def join(self, token: str, channel: str) -> None:
        await self._call("conversations.join", token, json={"channel": channel})

    async def history(
        self, token: str, channel: str, *, oldest: float, cursor: str, limit: int
    ) -> tuple[list[dict[str, Any]], str]:
        """A page of a channel's messages, newest first, and the next page's cursor."""
        params = {"channel": channel, "oldest": f"{oldest:.6f}", "limit": str(limit)}
        if cursor:
            params["cursor"] = cursor
        body = await self._call("conversations.history", token, params=params)
        return body.get("messages", []), _next(body)

    async def replies(self, token: str, channel: str, ts: str) -> list[dict[str, Any]]:
        """A thread's answers, without the message they answer."""
        found: list[dict[str, Any]] = []
        cursor = ""
        while True:
            params = {"channel": channel, "ts": ts, "limit": "200"}
            if cursor:
                params["cursor"] = cursor
            body = await self._call("conversations.replies", token, params=params)
            found += [m for m in body.get("messages", []) if m.get("ts") != ts]
            cursor = _next(body)
            if not cursor:
                return found

    # --- Messages ---------------------------------------------------------------------

    async def post(
        self,
        token: str,
        channel: str,
        text: str,
        *,
        blocks: list[dict[str, Any]] | None = None,
        thread_ts: str | None = None,
    ) -> tuple[str, str]:
        """Returns (channel id, ts). A user id as `channel` opens the app's DM."""
        payload: dict[str, Any] = {"channel": channel, "text": text, "unfurl_links": False}
        if blocks:
            payload["blocks"] = blocks
        if thread_ts:
            payload["thread_ts"] = thread_ts
        body = await self._call("chat.postMessage", token, json=payload)
        return body["channel"], body["ts"]

    async def update(
        self, token: str, channel: str, ts: str, text: str, blocks: list[dict[str, Any]]
    ) -> None:
        await self._call(
            "chat.update",
            token,
            json={"channel": channel, "ts": ts, "text": text, "blocks": blocks},
        )

    async def open_view(self, token: str, trigger_id: str, view: dict[str, Any]) -> None:
        await self._call("views.open", token, json={"trigger_id": trigger_id, "view": view})

    async def download(self, token: str, url: str, *, max_bytes: int) -> bytes:
        """A file's url_private_download (needs the bot token)."""
        if not url.startswith("https://files.slack.com/"):
            raise SlackError("unexpected_file_url")
        res = await self._send("GET", url, token)
        if "text/html" in res.headers.get("content-type", ""):
            # Slack serves its login page when the token can't read the file.
            raise SlackError("file_not_accessible")
        if len(res.content) > max_bytes:
            raise SlackError("file_too_large")
        return res.content

    # --- Transport --------------------------------------------------------------------

    async def _call(
        self,
        method: str,
        token: str | None,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        form: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        res = await self._send(
            "POST" if json is not None or form is not None else "GET",
            f"{API}/{method}",
            token,
            params=params,
            json=json,
            form=form,
        )
        try:
            body = res.json()
        except ValueError:
            raise SlackError("invalid_response", retryable=True) from None
        if not body.get("ok"):
            error = str(body.get("error", "unknown_error"))
            logger.warning("slack api error", extra={"method": method, "slack_error": error})
            raise SlackError(error)
        return body

    async def _send(
        self,
        method: str,
        url: str,
        token: str | None,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        form: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        for attempt in range(self._attempts):
            try:
                res = await self._http.request(
                    method, url, params=params, json=json, data=form, headers=headers
                )
            except httpx.TransportError:
                if attempt + 1 == self._attempts:
                    raise SlackError("unreachable", retryable=True) from None
                await asyncio.sleep(0.5 * 2**attempt)
                continue
            if res.status_code == 429 or res.status_code >= 500:
                if attempt + 1 == self._attempts:
                    raise SlackError(f"http_{res.status_code}", retryable=True)
                wait = float(res.headers.get("retry-after", 0.5 * 2**attempt))
                await asyncio.sleep(min(wait, 10.0))
                continue
            if res.status_code >= 400:
                raise SlackError(f"http_{res.status_code}")
            return res
        raise SlackError("unreachable", retryable=True)  # pragma: no cover


def _next(body: dict[str, Any]) -> str:
    return str((body.get("response_metadata") or {}).get("next_cursor") or "")


def _user(u: dict[str, Any]) -> SlackUser:
    profile = u.get("profile") or {}
    return SlackUser(
        id=u["id"],
        name=profile.get("real_name") or u.get("real_name") or u.get("name", ""),
        email=(profile.get("email") or "").lower() or None,
        is_bot=bool(u.get("is_bot")),
    )
