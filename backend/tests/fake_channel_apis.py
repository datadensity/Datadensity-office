"""Fake Slack Web API and Meta Graph API (WhatsApp Cloud API) for tests.

Tests set up workspace users, files and media, then inspect what was posted.
"""

import itertools
import json
from typing import Any
from urllib.parse import parse_qs

import httpx2 as httpx

SLACK_TOKEN = "xoxb-test-bot"
WA_TOKEN = "EAAG-test-token"
PHONE_NUMBER_ID = "1098765432"


class FakeChannelApis:
    def __init__(self) -> None:
        self.slack_users: dict[str, dict[str, Any]] = {}
        self.slack_files: dict[str, bytes] = {}
        self.slack_posts: list[dict[str, Any]] = []
        self.slack_updates: list[dict[str, Any]] = []
        self.slack_views: list[dict[str, Any]] = []
        # Channels: {"id", "name", "is_member", "is_private", "is_archived"} and their
        # messages, oldest first ("replies" holds a thread's answers).
        self.slack_channels: list[dict[str, Any]] = []
        self.slack_history: dict[str, list[dict[str, Any]]] = {}
        self.slack_missing_scope = False
        self.media: dict[str, tuple[str, bytes]] = {}  # media id -> (mime, content)
        self.wa_sent: list[dict[str, Any]] = []
        self.wa_fail_code: int | None = None
        self.calls: list[str] = []
        self._ts = itertools.count(1)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def slack_user(self, user_id: str, email: str, name: str = "", bot: bool = False) -> None:
        self.slack_users[user_id] = {
            "id": user_id,
            "is_bot": bot,
            "profile": {"email": email, "real_name": name or email.split("@")[0]},
        }

    # --- Dispatch ---------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        self.calls.append(f"{request.method} {host}{request.url.path}")
        if host == "slack.com":
            return self._slack(request)
        if host == "files.slack.com":
            if request.headers.get("authorization") != f"Bearer {SLACK_TOKEN}":
                return httpx.Response(
                    200, text="<html>login</html>", headers={"content-type": "text/html"}
                )
            content = self.slack_files.get(str(request.url))
            return httpx.Response(404) if content is None else httpx.Response(200, content=content)
        if host == "graph.facebook.com":
            return self._graph(request)
        if host == "lookaside.fbsbx.com":
            media_id = request.url.params.get("mid", "")
            return httpx.Response(200, content=self.media[media_id][1])
        return httpx.Response(404)

    # --- Slack ------------------------------------------------------------------------

    def _slack(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.removeprefix("/api/")
        if method == "oauth.v2.access":
            form = parse_qs(request.content.decode())
            if form.get("code") != ["good-code"]:
                return _ok(False, error="invalid_code")
            return _ok(
                access_token=SLACK_TOKEN,
                bot_user_id="UBOT",
                team={"id": "T1", "name": "Acme Workspace"},
            )
        if request.headers.get("authorization") != f"Bearer {SLACK_TOKEN}":
            return _ok(False, error="invalid_auth")
        body = json.loads(request.content) if request.content else {}
        if method == "users.info":
            user = self.slack_users.get(request.url.params.get("user", ""))
            return _ok(user=user) if user else _ok(False, error="user_not_found")
        if method == "auth.test":
            return _ok(url="https://acme.slack.com/")
        if method.startswith("conversations."):
            return self._conversations(method, request.url.params, body)
        if method == "users.lookupByEmail":
            email = request.url.params.get("email", "")
            user = next(
                (u for u in self.slack_users.values() if u["profile"]["email"] == email), None
            )
            return _ok(user=user) if user else _ok(False, error="users_not_found")
        if method == "chat.postMessage":
            ts = f"1700000000.{next(self._ts):06d}"
            channel = body["channel"]
            dm = "D" + channel[1:] if channel.startswith("U") else channel
            self.slack_posts.append({**body, "ts": ts, "posted_to": dm})
            return _ok(channel=dm, ts=ts)
        if method == "chat.update":
            self.slack_updates.append(body)
            return _ok(channel=body["channel"], ts=body["ts"])
        if method == "views.open":
            self.slack_views.append(body)
            return _ok()
        if method == "auth.revoke":
            return _ok(revoked=True)
        return _ok(False, error="unknown_method")

    def _conversations(self, method: str, params: Any, body: Any) -> httpx.Response:
        if self.slack_missing_scope:
            return _ok(False, error="missing_scope")
        if method == "conversations.list":
            return _ok(channels=self.slack_channels)
        wanted = body.get("channel") or params.get("channel")
        channel = next((c for c in self.slack_channels if c["id"] == wanted), None)
        if channel is None:
            return _ok(False, error="channel_not_found")
        if method == "conversations.info":
            return _ok(channel=channel)
        if method == "conversations.join":
            channel["is_member"] = True
            return _ok(channel=channel)
        if not channel.get("is_member"):
            return _ok(False, error="not_in_channel")
        messages = self.slack_history.get(channel["id"], [])
        if method == "conversations.replies":
            parent = next(m for m in messages if m["ts"] == params["ts"])
            return _ok(messages=[parent, *parent["replies"]])
        start = int(params.get("cursor") or 0)
        limit = min(int(params["limit"]), 2)  # small pages, to exercise the paging
        newest = [
            {k: v for k, v in m.items() if k != "replies"}
            | ({"reply_count": len(m["replies"])} if m.get("replies") else {})
            for m in reversed(messages)
            if float(m["ts"]) > float(params["oldest"])
        ]
        more = str(start + limit) if len(newest) > start + limit else ""
        return _ok(messages=newest[start : start + limit], response_metadata={"next_cursor": more})

    # --- Graph (WhatsApp) -------------------------------------------------------------

    def _graph(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {WA_TOKEN}":
            return httpx.Response(
                401, json={"error": {"message": "Invalid OAuth access token", "code": 190}}
            )
        path = request.url.path.split("/", 2)[2]  # drop the version
        if path == PHONE_NUMBER_ID:
            return httpx.Response(
                200,
                json={"display_phone_number": "+91 80000 00000", "verified_name": "Acme Labs"},
            )
        if path == f"{PHONE_NUMBER_ID}/messages":
            if self.wa_fail_code is not None:
                return httpx.Response(
                    400,
                    json={"error": {"message": "Re-engagement message", "code": self.wa_fail_code}},
                )
            body = json.loads(request.content)
            wamid = f"wamid.OUT{len(self.wa_sent) + 1}"
            self.wa_sent.append({**body, "id": wamid})
            return httpx.Response(200, json={"messages": [{"id": wamid}]})
        if path in self.media:
            mime, content = self.media[path]
            return httpx.Response(
                200,
                json={
                    "url": f"https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid={path}",
                    "mime_type": mime,
                    "file_size": len(content),
                },
            )
        return httpx.Response(404, json={"error": {"message": "Unknown path", "code": 100}})


def _ok(ok: bool = True, **fields: Any) -> httpx.Response:
    return httpx.Response(200, json={"ok": ok, **fields})
