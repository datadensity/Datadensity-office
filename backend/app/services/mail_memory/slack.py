"""Slack in the company memory (D-058): messages in the channels the app is in, as
they come and from the past.

The app joins every public channel when Slack is connected (Slack shows that it
joined). It is in a private channel only when someone there invites it. Messages
between people in direct messages are not available to an app, and not asked for.
"""

import asyncio
import html
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.incoming import IncomingMessage
from app.channels.rules import is_document
from app.db.base import utc_now
from app.db.models import Channel
from app.integrations.file_text import file_text, readable
from app.integrations.slack import SlackError
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.services.channels.connections import ChannelDirectory
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.mail_memory.chats import REMEMBER_CHAT, headline, message_item
from app.services.mail_memory.history import floor_of
from app.services.mail_memory.imports import Place, Step
from app.services.mail_memory.store import MailStore, NewMail, item_key

logger = logging.getLogger(__name__)

PAGE = 50  # messages per step
OVERLAP = timedelta(days=1)  # looked at again, for messages whose event was lost
WITH_WORDS = (None, "file_share", "thread_broadcast", "me_message")
# What Slack answers when the app was installed before it asked to read channels.
RECONNECT = (
    "Slack needs new permissions to read channels. Add them to the Slack app "
    "(docs/setup.md, B7), then press Reconnect next to Slack."
)


def said_by_someone(event: dict[str, Any], bot_user_id: str) -> bool:
    return bool(
        event.get("user")
        and event.get("user") != bot_user_id
        and event.get("ts")
        and event.get("subtype") in WITH_WORDS
        and (event.get("text") or event.get("files"))
    )


async def queue_slack(
    queue: JobQueue, organization_id: uuid.UUID, team_id: str, event: dict[str, Any]
) -> None:
    keep = ("user", "ts", "thread_ts", "text", "channel", "channel_type", "subtype", "files")
    await queue.enqueue(
        REMEMBER_CHAT,
        {"source": "slack", "team": team_id, "event": {k: event[k] for k in keep if k in event}},
        organization_id=organization_id,
        dedupe_key=f"{REMEMBER_CHAT}:slack:{team_id}:{event.get('channel')}:{event.get('ts')}",
        max_attempts=5,
    )


class _Workspace:
    """One connected workspace: its token, address, and names once looked up."""

    def __init__(self, token: str, team_id: str, url: str, bot_user_id: str) -> None:
        self.token = token
        self.team_id = team_id
        self.url = url
        self.bot_user_id = bot_user_id


class SlackMemory:
    def __init__(
        self,
        gateway: ChannelGateway,
        sessions: async_sessionmaker[AsyncSession],
        *,
        years: int,
        max_bytes: int,
    ) -> None:
        self._gateway = gateway
        self._slack = gateway.clients.slack
        self._sessions = sessions
        self._years = years
        self._max_bytes = max_bytes
        self._names: dict[tuple[str, str], str] = {}  # (team, user or channel id) -> name

    # --- As they come -----------------------------------------------------------------

    async def remember(self, job: ClaimedJob) -> None:
        """The `remember_chat` job: one Slack or WhatsApp message."""
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        org_id = job.organization_id
        if job.payload["source"] == "whatsapp":
            incoming = IncomingMessage.model_validate(job.payload["message"])
            async with self._sessions() as db:
                await MailStore(db).add(org_id, message_item(incoming))
            return
        event = job.payload["event"]
        try:
            with channel_errors():
                w = await self._workspace(org_id)
                if w is None or w.team_id != job.payload["team"]:
                    return
                channel = str(event["channel"])
                direct = event.get("channel_type") == "im" or channel.startswith("D")
                name = "" if direct else await self._channel_name(w, channel)
                await self._keep(org_id, w, event, channel, name, direct=direct)
        except ChannelFailure as exc:
            raise JobError(exc.message, retryable=exc.retryable) from exc

    # --- The past ---------------------------------------------------------------------

    async def history(self, place: Place) -> Step:
        """One page of one channel. The cursor holds the channels still to read, each
        with the moment to read back to, and those read before."""
        org_id, cursor = place.organization_id, dict(place.cursor)
        try:
            with channel_errors():
                w = await self._workspace(org_id)
                if w is None:
                    raise JobError("Slack is not connected.", retryable=False)
                if "queue" not in cursor:
                    return Step(await self._plan(w, cursor))
                if not cursor["queue"]:
                    return self._finished(cursor)
                return await self._page(org_id, w, cursor)
        except ChannelFailure as exc:
            if "missing_scope" in exc.message:
                raise JobError(RECONNECT, retryable=False) from exc
            raise JobError(exc.message, retryable=exc.retryable) from exc

    async def _plan(self, w: _Workspace, cursor: dict[str, Any]) -> dict[str, Any]:
        """Join the public channels, and list what to read: a channel never read, from
        the limit; one read before, from the last time."""
        read: dict[str, float] = cursor.get("read", {})
        floor = floor_of(self._years)
        queue = []
        for c in await self._slack.channels(w.token):
            member = bool(c.get("is_member"))
            if not member and not c.get("is_private") and not c.get("is_archived"):
                try:
                    await self._slack.join(w.token, c["id"])
                    member = True
                except SlackError as exc:
                    if exc.retryable or exc.error == "missing_scope":
                        raise
                    logger.info("slack channel not joined", extra={"slack_error": exc.error})
            if member:
                oldest = read.get(c["id"], floor.timestamp() if floor else 0)
                queue.append([c["id"], str(c.get("name", "")), oldest])
        since = (utc_now() - OVERLAP).timestamp()
        return {"read": read, "queue": queue, "page": "", "since": since}

    @staticmethod
    def _finished(cursor: dict[str, Any]) -> Step:
        return Step({"read": cursor["read"]}, done=True)

    async def _page(self, org_id: uuid.UUID, w: _Workspace, cursor: dict[str, Any]) -> Step:
        channel, name, oldest = cursor["queue"][0]
        try:
            messages, following = await self._slack.history(
                w.token, channel, oldest=oldest, cursor=cursor["page"], limit=PAGE
            )
        except SlackError as exc:
            if exc.retryable or exc.revoked or exc.error == "missing_scope":
                raise
            # Archived or closed to the app meanwhile: go on with the others.
            logger.info("slack channel not read", extra={"slack_error": exc.error})
            messages, following = [], ""
        imported, times = 0, []
        for m in messages:
            thread = [m]
            if m.get("reply_count") and m.get("ts"):
                thread += await self._slack.replies(w.token, channel, m["ts"])
            for said in thread:
                if said_by_someone(said, w.bot_user_id):
                    parent = str(m.get("text") or "") if said is not m else ""
                    if await self._keep(org_id, w, said, channel, name, parent=parent):
                        imported += 1
                    times.append(_time(said["ts"]))
        reached = min(times, default=None)
        if following:
            return Step({**cursor, "page": following}, imported, reached=reached)
        read = {**cursor["read"], channel: cursor["since"]}
        rest = {**cursor, "read": read, "queue": cursor["queue"][1:], "page": ""}
        if rest["queue"]:
            return Step(rest, imported, reached=reached)
        return Step({"read": read}, imported, done=True, reached=reached)

    # --- One message ------------------------------------------------------------------

    async def _keep(
        self,
        org_id: uuid.UUID,
        w: _Workspace,
        event: dict[str, Any],
        channel: str,
        channel_name: str,
        *,
        direct: bool = False,
        parent: str = "",
    ) -> bool:
        """False if it was stored already."""
        ts, thread = str(event["ts"]), str(event.get("thread_ts") or "")
        key = item_key(f"slack:{w.team_id}:{channel}:{ts}")
        async with self._sessions() as db:
            store = MailStore(db)
            if await store.has(org_id, key) is not None:
                return False
            if thread and thread != ts and not parent:
                above = await store.has(org_id, item_key(f"slack:{w.team_id}:{channel}:{thread}"))
                parent = above.subject if above else ""
        who = await self._user_name(w, str(event["user"]))
        text = await self._readable_text(w, str(event.get("text") or ""))
        at = _time(ts)
        place = "Message to the app" if direct else f"#{channel_name}"
        names = [str(f.get("name") or f.get("title") or "file") for f in event.get("files") or []]
        lines = [f"Slack {place}, {at:%Y-%m-%d}"]
        if parent:
            lines.append(f"In reply to: {headline(await self._readable_text(w, parent))}")
        lines.append(f"{who}: {text}")
        if names:
            lines.append(f"Files: {', '.join(names)}")
        pieces = [("message", "\n".join(lines))]
        for f in event.get("files") or []:
            pieces += await self._file(w, f, direct=direct)
        item = NewMail(
            mailbox="",
            gmail_id=key,
            thread_id=thread[:64],
            sender=str(event["user"]),
            sender_name=who,
            subject=headline(text or ", ".join(names)),
            received_at=at,
            attachment_names=names,
            pieces=pieces,
            source="slack",
            place=place,
            link=f"{w.url}archives/{channel}/p{ts.replace('.', '')}" if w.url else "",
        )
        async with self._sessions() as db:
            return await MailStore(db).add(org_id, item) is not None

    async def _file(self, w: _Workspace, f: dict[str, Any], *, direct: bool) -> list:
        name = str(f.get("name") or f.get("title") or "file")
        mime = str(f.get("mimetype") or "")
        url = str(f.get("url_private_download") or f.get("url_private") or "")
        if not url or not readable(name, mime) or int(f.get("size") or 0) > self._max_bytes:
            return []
        if direct and is_document(name, mime):
            return []  # sent to the app: filed under Documents, and kept from there
        try:
            content = await self._slack.download(w.token, url, max_bytes=self._max_bytes)
        except SlackError as exc:
            if exc.retryable:
                raise
            return []
        text = await asyncio.to_thread(file_text, content, name, mime)
        return [(name, text)] if text.strip() else []

    # --- Names and text ---------------------------------------------------------------

    async def _workspace(self, org_id: uuid.UUID) -> _Workspace | None:
        async with self._gateway.directory() as d:
            conn = await d.connection(org_id, Channel.SLACK)
            if conn is None:
                return None
            settings = ChannelDirectory.settings(conn)
            token, team = d.secret(conn), conn.external_account
        url = str(settings.get("url") or "")
        if not url:
            url = await self._slack.workspace_url(token)
            async with self._gateway.directory() as d:
                conn = await d.connection(org_id, Channel.SLACK)
                if conn is not None:
                    await d.update_settings(conn, url=url)
        return _Workspace(token, team, url, str(settings.get("bot_user_id", "")))

    async def _user_name(self, w: _Workspace, user_id: str) -> str:
        key = (w.team_id, user_id)
        if key not in self._names:
            try:
                self._names[key] = (await self._slack.user(w.token, user_id)).name or user_id
            except SlackError as exc:
                if exc.retryable or exc.revoked:
                    raise
                self._names[key] = user_id  # deleted, or from another workspace
        return self._names[key]

    async def _channel_name(self, w: _Workspace, channel: str) -> str:
        key = (w.team_id, channel)
        if key not in self._names:
            try:
                self._names[key] = await self._slack.channel_name(w.token, channel)
            except SlackError as exc:
                if exc.retryable or exc.revoked:
                    raise
                return channel
        return self._names[key]

    async def _readable_text(self, w: _Workspace, text: str) -> str:
        """Slack's markup as words: <@U1> → @Ravi, <#C1|sales> → #sales, links open."""
        for user_id in dict.fromkeys(re.findall(r"<@([A-Z0-9]+)(?:\|[^>]*)?>", text)):
            name = await self._user_name(w, user_id)
            text = re.sub(rf"<@{user_id}(?:\|[^>]*)?>", lambda _, n=name: f"@{n}", text)
        text = re.sub(r"<#[A-Z0-9]+\|([^>]*)>", r"#\1", text)
        text = re.sub(r"<((?:https?|mailto):[^|>]+)\|([^>]*)>", r"\2 (\1)", text)
        text = re.sub(r"<((?:https?|mailto):[^>]+)>", r"\1", text)
        return html.unescape(text).strip()


def _time(ts: str) -> datetime:
    try:
        return datetime.fromtimestamp(float(ts), UTC)
    except ValueError:
        return utc_now()
