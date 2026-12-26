"""The `gmail_sync` job: take new finance mail from a connected mailbox.

Polls Gmail's history (every few minutes, and on "Sync now") instead of
push notifications, which need a Pub/Sub topic per deployment (D-030). The
first sync looks back two days; later ones continue from the saved history id.
Only relevant messages (app/channels/rules.py) become IncomingMessages in the
Inbox. Every new message (relevant or not), and what the mailbox sent, is also
queued for the company memory (D-056, D-058), so the copilot can search it later.
"""

import asyncio
import contextlib
import logging
import uuid

from app.channels.email_pdf import EMAIL_BODY
from app.channels.incoming import IncomingMessage
from app.channels.rules import gmail_relevant, invoice_in_body, is_document
from app.db.models import Channel
from app.integrations.gmail import GmailClient, GmailMessage, HistoryExpired
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.models.messages import Attachment, Source
from app.services.channels.connections import ChannelDirectory
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.channels.pipeline import enqueue_message
from app.services.mail_memory.indexer import queue_index
from app.services.mail_memory.store import MailStore

logger = logging.getLogger(__name__)

GMAIL_SYNC = "gmail_sync"
FIRST_SYNC_QUERY = "in:inbox newer_than:2d"
FIRST_SYNC_LIMIT = 25
SYNC_LIMIT = 50
SENT_QUERY = "in:sent newer_than:2d"
SKIP_LABELS = frozenset({"DRAFT", "SPAM", "TRASH", "CHAT"})


def skipped(labels: tuple[str, ...]) -> bool:
    """Drafts, spam, bin and chats never count. Sent mail counts only when it also
    reached the inbox: a message someone sends to their own address carries both
    SENT and INBOX, while the mailbox's outgoing mail (welcome emails, payslips)
    carries SENT only."""
    return bool(SKIP_LABELS.intersection(labels)) or ("SENT" in labels and "INBOX" not in labels)


async def queue_sync(queue: JobQueue, organization_id: uuid.UUID) -> uuid.UUID:
    return await queue.enqueue(
        GMAIL_SYNC,
        {},
        organization_id=organization_id,
        dedupe_key=f"{GMAIL_SYNC}:{organization_id}",
        max_attempts=3,
    )


def body_file_name(subject: str) -> str:
    safe = "".join(c if c.isalnum() or c in " -_" else " " for c in subject).strip()
    return f"Email - {' '.join(safe.split())[:60] or 'no subject'}.pdf"


def to_incoming(m: GmailMessage) -> IncomingMessage:
    files = [
        Attachment(
            file_name=a.file_name,
            mime_type=a.mime_type,
            size_bytes=a.size_bytes,
            ref=f"{m.id}:{a.attachment_id}",
        )
        for a in m.attachments
        if is_document(a.file_name, a.mime_type)
    ][:10]
    if not files and invoice_in_body(m.subject, m.text):
        # No attached document, but the email itself is an invoice or receipt.
        files = [
            Attachment(
                file_name=body_file_name(m.subject),
                mime_type="application/pdf",
                size_bytes=0,
                ref=f"{m.id}:{EMAIL_BODY}",
            )
        ]
    return IncomingMessage(
        channel=Source.GMAIL,
        external_id=f"gmail:{m.id}",
        sender=m.from_address,
        sender_name=m.from_name,
        subject=m.subject[:500],
        content=m.text,
        thread_id=m.thread_id,
        received_at=m.received_at,
        attachments=files,
    )


class GmailSync:
    def __init__(self, gateway: ChannelGateway, queue: JobQueue, *, memory: bool = False) -> None:
        self._gateway = gateway
        self._queue = queue
        self._memory = memory  # also keep every new email for the copilot's search (D-056)

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        org_id = job.organization_id
        async with self._gateway.directory() as d:
            conn = await d.connection(org_id, Channel.GMAIL)
            if conn is None or conn.connected_by_user_id is None:
                return
            history_id = ChannelDirectory.settings(conn).get("history_id")
            owner = conn.connected_by_user_id
        gmail = GmailClient(self._gateway.clients.workspace.api(owner))
        try:
            with channel_errors():
                ids, latest = await self._new_ids(gmail, history_id)
                taken = 0
                for message_id in ids:
                    m = await gmail.message(message_id)
                    if skipped(m.label_ids):
                        continue
                    if self._memory:
                        await queue_index(self._queue, org_id, m.id)
                    if await self._relevant(org_id, m):
                        await enqueue_message(self._queue, org_id, to_incoming(m))
                        taken += 1
                if self._memory:
                    await self._remember_sent(org_id, gmail)
        except ChannelFailure as exc:
            async with self._gateway.directory() as d:
                conn = await d.connection(org_id, Channel.GMAIL)
                if conn is not None:
                    await d.record_error(conn, exc.message)
            raise JobError(exc.message, retryable=exc.retryable) from exc
        async with self._gateway.directory() as d:
            conn = await d.connection(org_id, Channel.GMAIL)
            if conn is not None:
                await d.update_settings(conn, history_id=latest)
                await d.record_ok(conn, synced=True)
        logger.info("gmail synced", extra={"checked": len(ids), "taken": taken})

    async def _remember_sent(self, org_id: uuid.UUID, gmail: GmailClient) -> None:
        """Sent mail, for the memory only: half of a conversation is what we wrote."""
        ids = await gmail.recent(SENT_QUERY, limit=SYNC_LIMIT)
        async with self._gateway.directory() as d:
            known = await MailStore(d.db).known(org_id, ids)
        for message_id in ids:
            if message_id not in known:
                await queue_index(self._queue, org_id, message_id)

    async def _new_ids(self, gmail: GmailClient, history_id: str | None) -> tuple[list[str], str]:
        if history_id:
            try:
                return await gmail.added_since(history_id, limit=SYNC_LIMIT)
            except HistoryExpired:
                logger.info("gmail history expired; starting again")
        _, latest = await gmail.profile()
        return await gmail.recent(FIRST_SYNC_QUERY, limit=FIRST_SYNC_LIMIT), latest

    async def _relevant(self, org_id: uuid.UUID, m: GmailMessage) -> bool:
        async with self._gateway.directory() as d:
            member = await d.member_by_email(org_id, m.from_address)
        has_document = any(is_document(a.file_name, a.mime_type) for a in m.attachments)
        return gmail_relevant(
            subject=m.subject,
            has_document=has_document,
            from_member=member is not None,
            body=m.text,
        )


class GmailPoller:
    """Queues a sync for every connected mailbox every few minutes. Runs next to
    the job worker; the dedupe key keeps several pollers from piling up syncs."""

    def __init__(self, gateway: ChannelGateway, queue: JobQueue, *, minutes: int) -> None:
        self._gateway = gateway
        self._queue = queue
        self._interval = minutes * 60

    async def run_once(self) -> int:
        async with self._gateway.directory() as d:
            orgs = [c.organization_id for c in await d.active(Channel.GMAIL)]
        for org_id in orgs:
            await queue_sync(self._queue, org_id)
        return len(orgs)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("gmail poll failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self._interval)
