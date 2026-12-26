"""Gmail API on behalf of the user who connected the mailbox.

Scopes: gmail.readonly, a restricted scope (Google verification is needed before
other people's mailboxes can be connected in production; see docs/setup.md, B10),
and gmail.send, for the emails Datadensity office sends itself, such as an employee's
welcome email (D-048). It never sends replies to incoming mail.
"""

import base64
import html
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Any

from app.integrations.google_api import GoogleApi, GoogleNotFound

GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

MAX_BODY_CHARS = 20_000


class HistoryExpired(Exception):
    """The saved history id is too old; start again from the latest."""


@dataclass(frozen=True)
class GmailAttachment:
    file_name: str
    mime_type: str
    size_bytes: int
    attachment_id: str


@dataclass(frozen=True)
class GmailMessage:
    id: str
    thread_id: str
    from_address: str
    from_name: str
    subject: str
    text: str
    received_at: datetime
    label_ids: tuple[str, ...]
    attachments: list[GmailAttachment] = field(default_factory=list)
    to: str = ""


@dataclass(frozen=True)
class GmailHeaders:
    """A search match: who, what and when, without the body (live search, D-056)."""

    id: str
    thread_id: str
    from_address: str
    from_name: str
    subject: str
    received_at: datetime
    snippet: str


class GmailClient:
    def __init__(self, api: GoogleApi) -> None:
        self._api = api

    async def send(self, message: bytes) -> str:
        """Send a complete RFC 5322 message (email.message.EmailMessage.as_bytes());
        returns Gmail's message id."""
        raw = base64.urlsafe_b64encode(message).decode()
        # Not retried here: a lost response could mean a second copy of the email.
        body = await self._api.request(
            "POST", f"{BASE}/messages/send", json={"raw": raw}, retry=False
        )
        return str(body.get("id", ""))

    async def profile(self) -> tuple[str, str]:
        """(email address, current history id)."""
        body = await self._api.request("GET", f"{BASE}/profile")
        return body["emailAddress"].lower(), str(body["historyId"])

    async def recent(self, query: str, *, limit: int) -> list[str]:
        body = await self._api.request(
            "GET", f"{BASE}/messages", params={"q": query, "maxResults": str(limit)}
        )
        return [m["id"] for m in body.get("messages", [])]

    async def search(self, query: str, *, limit: int) -> list[str]:
        """Message ids matching a Gmail search (the whole mailbox, as in Gmail)."""
        return await self.recent(query, limit=limit)

    async def headers(self, message_id: str) -> GmailHeaders:
        body = await self._api.request(
            "GET",
            f"{BASE}/messages/{message_id}",
            params=[
                ("format", "metadata"),
                ("metadataHeaders", "From"),
                ("metadataHeaders", "Subject"),
            ],
        )
        headers = {
            h["name"].lower(): h["value"] for h in body.get("payload", {}).get("headers", [])
        }
        name, address = parseaddr(headers.get("from", ""))
        return GmailHeaders(
            id=body["id"],
            thread_id=body.get("threadId", ""),
            from_address=address.lower(),
            from_name=name,
            subject=headers.get("subject", ""),
            received_at=datetime.fromtimestamp(int(body.get("internalDate", "0")) / 1000, UTC),
            snippet=html.unescape(body.get("snippet", "")),
        )

    async def added_since(self, history_id: str, *, limit: int) -> tuple[list[str], str]:
        """Ids of messages added to the inbox since `history_id`, and the new id."""
        ids: list[str] = []
        latest = history_id
        page: str | None = None
        while True:
            params = {
                "startHistoryId": history_id,
                "historyTypes": "messageAdded",
                "labelId": "INBOX",
                "maxResults": "100",
            }
            if page:
                params["pageToken"] = page
            try:
                body = await self._api.request("GET", f"{BASE}/history", params=params)
            except GoogleNotFound:
                raise HistoryExpired from None
            latest = str(body.get("historyId", latest))
            for h in body.get("history", []):
                for added in h.get("messagesAdded", []):
                    mid = added["message"]["id"]
                    if mid not in ids:
                        ids.append(mid)
            page = body.get("nextPageToken")
            if not page or len(ids) >= limit:
                return ids[:limit], latest

    async def message(self, message_id: str) -> GmailMessage:
        body = await self._api.request(
            "GET", f"{BASE}/messages/{message_id}", params={"format": "full"}
        )
        return parse_message(body)

    async def attachment(self, message_id: str, attachment_id: str) -> bytes:
        body = await self._api.request(
            "GET", f"{BASE}/messages/{message_id}/attachments/{attachment_id}"
        )
        return _b64(body.get("data", ""))


def parse_message(body: dict[str, Any]) -> GmailMessage:
    payload = body.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    name, address = parseaddr(headers.get("from", ""))
    plain: list[str] = []
    rich: list[str] = []
    attachments: list[GmailAttachment] = []
    _walk(payload, plain, rich, attachments)
    text = "\n".join(plain) if plain else _strip_html("\n".join(rich))
    internal = int(body.get("internalDate", "0")) / 1000
    return GmailMessage(
        id=body["id"],
        thread_id=body.get("threadId", ""),
        from_address=address.lower(),
        from_name=name,
        subject=headers.get("subject", ""),
        text=text.strip()[:MAX_BODY_CHARS],
        received_at=datetime.fromtimestamp(internal, UTC),
        label_ids=tuple(body.get("labelIds", [])),
        attachments=attachments,
        to=headers.get("to", ""),
    )


def _walk(
    part: dict[str, Any], plain: list[str], rich: list[str], files: list[GmailAttachment]
) -> None:
    mime = part.get("mimeType", "")
    data = part.get("body", {})
    if part.get("filename") and data.get("attachmentId"):
        files.append(
            GmailAttachment(
                file_name=part["filename"],
                mime_type=mime or "application/octet-stream",
                size_bytes=int(data.get("size", 0)),
                attachment_id=data["attachmentId"],
            )
        )
        return
    if mime == "text/plain" and data.get("data"):
        plain.append(_b64(data["data"]).decode("utf-8", "replace"))
    elif mime == "text/html" and data.get("data"):
        rich.append(_b64(data["data"]).decode("utf-8", "replace"))
    for child in part.get("parts", []):
        _walk(child, plain, rich, files)


def _b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


_TAGS = re.compile(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", re.S | re.I)


def _strip_html(text: str) -> str:
    return re.sub(r"\n\s*\n+", "\n\n", html.unescape(_TAGS.sub(" ", text)))
