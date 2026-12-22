"""Reading Slack and WhatsApp webhook payloads into IncomingMessages and
button presses. Pure: anything that isn't for us comes back as None."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.channels import notices
from app.channels.incoming import MAX_ATTACHMENTS, MAX_CONTENT, IncomingMessage
from app.models.messages import Attachment, Source

# --- Slack ------------------------------------------------------------------------------


def _slack_time(ts: str) -> datetime:
    try:
        return datetime.fromtimestamp(float(ts), UTC)
    except (TypeError, ValueError):
        return datetime.now(UTC)


def slack_message(team_id: str, event: dict[str, Any], bot_user_id: str) -> IncomingMessage | None:
    """A DM to the app, or a mention of it in a channel."""
    kind = event.get("type")
    user = event.get("user")
    if not user or user == bot_user_id or event.get("bot_id"):
        return None
    if kind == "message":
        if event.get("channel_type") != "im" or event.get("subtype") not in (None, "file_share"):
            return None
    elif kind != "app_mention":
        return None
    channel = str(event.get("channel", ""))
    ts = str(event.get("ts", ""))
    if not channel or not ts:
        return None
    files = [
        Attachment(
            file_name=str(f.get("name") or f.get("title") or "file"),
            mime_type=str(f.get("mimetype") or "application/octet-stream"),
            size_bytes=f.get("size"),
            ref=str(f.get("url_private_download") or f.get("url_private") or ""),
        )
        for f in event.get("files", [])
        if f.get("url_private_download") or f.get("url_private")
    ][:MAX_ATTACHMENTS]
    # In a channel, answer in a thread under the mention; in a DM, just reply.
    thread = str(event.get("thread_ts") or (ts if kind == "app_mention" else ""))
    return IncomingMessage(
        channel=Source.SLACK,
        external_id=f"slack:{team_id}:{channel}:{ts}",
        sender=str(user),
        content=str(event.get("text") or "")[:MAX_CONTENT],
        thread_id=thread,
        received_at=_slack_time(ts),
        attachments=files,
        reply_to={"channel": channel, "thread_ts": thread},
    )


@dataclass(frozen=True)
class SlackDecision:
    team_id: str
    user_id: str
    request_id: UUID
    decision: str
    reason: str
    reply_to: dict[str, str]
    dedupe: str


@dataclass(frozen=True)
class SlackRejectDialog:
    team_id: str
    trigger_id: str
    private_metadata: str
    summary: str


def slack_interaction(payload: dict[str, Any]) -> SlackDecision | SlackRejectDialog | None:
    team_id = str((payload.get("team") or {}).get("id", ""))
    user_id = str((payload.get("user") or {}).get("id", ""))
    if payload.get("type") == "block_actions":
        action = (payload.get("actions") or [{}])[0]
        try:
            request_id = UUID(str(action.get("value", "")))
        except ValueError:
            return None
        channel = str((payload.get("channel") or {}).get("id", ""))
        message = payload.get("message") or {}
        ts = str(message.get("ts", ""))
        reply_to = {"channel": channel, "thread_ts": ts}
        if action.get("action_id") == notices.APPROVE_ACTION:
            return SlackDecision(
                team_id,
                user_id,
                request_id,
                notices.APPROVE,
                "",
                reply_to,
                f"slack:{team_id}:{user_id}:{request_id}:{action.get('action_ts', ts)}",
            )
        if action.get("action_id") == notices.REJECT_ACTION:
            meta = json.dumps({"r": str(request_id), "c": channel, "t": ts})
            first_line = str(message.get("text", "")).split("\n", 1)[0]
            return SlackRejectDialog(
                team_id,
                str(payload.get("trigger_id", "")),
                meta,
                first_line.removeprefix("Approval needed: "),
            )
        return None
    if payload.get("type") == "view_submission":
        view = payload.get("view") or {}
        if view.get("callback_id") != notices.REJECT_VIEW:
            return None
        try:
            meta = json.loads(view.get("private_metadata") or "{}")
            request_id = UUID(meta["r"])
        except (ValueError, KeyError):
            return None
        values = (view.get("state") or {}).get("values") or {}
        reason = str(
            ((values.get(notices.REASON_BLOCK) or {}).get(notices.REASON_INPUT) or {}).get("value")
            or ""
        )
        return SlackDecision(
            team_id,
            user_id,
            request_id,
            notices.REJECT,
            reason.strip()[:500],
            {"channel": meta.get("c", ""), "thread_ts": meta.get("t", "")},
            f"slack:{team_id}:{user_id}:{request_id}:{view.get('id', '')}",
        )
    return None


# --- WhatsApp ---------------------------------------------------------------------------

_IMAGE_SUFFIX = {"image/jpeg": ".jpg", "image/png": ".png"}


def whatsapp_message(m: dict[str, Any], names: dict[str, str]) -> IncomingMessage | None:
    kind = m.get("type")
    sender = str(m.get("from", ""))
    if not sender or not m.get("id"):
        return None
    content = ""
    files: list[Attachment] = []
    if kind == "text":
        content = str((m.get("text") or {}).get("body", ""))
    elif kind == "document":
        doc = m.get("document") or {}
        files.append(
            Attachment(
                file_name=str(doc.get("filename") or "document.pdf"),
                mime_type=str(doc.get("mime_type") or "application/octet-stream"),
                ref=str(doc.get("id", "")),
            )
        )
        content = str(doc.get("caption", ""))
    elif kind == "image":
        img = m.get("image") or {}
        mime = str(img.get("mime_type") or "image/jpeg")
        files.append(
            Attachment(
                file_name=f"photo{_IMAGE_SUFFIX.get(mime, '.jpg')}",
                mime_type=mime,
                ref=str(img.get("id", "")),
            )
        )
        content = str(img.get("caption", ""))
    else:
        return None  # audio, stickers, reactions, locations: not for finance
    try:
        received = datetime.fromtimestamp(int(m.get("timestamp", 0)), UTC)
    except (TypeError, ValueError):
        received = datetime.now(UTC)
    return IncomingMessage(
        channel=Source.WHATSAPP,
        external_id=f"whatsapp:{m['id']}",
        sender=sender,
        sender_name=names.get(sender, ""),
        content=content[:MAX_CONTENT],
        received_at=received,
        attachments=files,
        reply_to={"to": sender, "message_id": str(m["id"])},
    )


def whatsapp_decision(m: dict[str, Any]) -> tuple[str, UUID] | None:
    """A press of our Approve / Reject button (interactive or template quick reply)."""
    if m.get("type") == "interactive":
        reply = (m.get("interactive") or {}).get("button_reply") or {}
        return notices.parse_button(str(reply.get("id", "")))
    if m.get("type") == "button":
        return notices.parse_button(str((m.get("button") or {}).get("payload", "")))
    return None


WHATSAPP_STATUSES = {"sent": "SENT", "delivered": "DELIVERED", "read": "READ", "failed": "FAILED"}
