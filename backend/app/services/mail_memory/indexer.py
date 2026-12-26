"""Filling the company memory with email (D-056, D-058).

    gmail_sync ─► index_mail job per new email ─► text of the email and of its PDFs
        ─► pieces in mail_chunks ─► vectors (when a Voyage key is set)
    memory_import (history.py) ─► the same for past mail, plus amounts found by rules

Nothing here is billed by Anthropic. New documents are read by the document reader
for the Documents page anyway, and records.py copies what it found.
"""

import asyncio
import logging
import re
import uuid
from datetime import datetime
from email.utils import getaddresses

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.rules import invoice_in_body
from app.db.base import as_utc
from app.db.models import Channel, Organization
from app.integrations.file_text import file_text, readable
from app.integrations.gmail import GmailClient, GmailMessage
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.mail_memory.estimate import estimate
from app.mail_memory.text import Embedder, EmbedError
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.mail_memory.store import MailStore, NewFact, NewMail

logger = logging.getLogger(__name__)

INDEX_MAIL = "index_mail"
EMBED_BATCH = 256  # pieces given vectors at once, the newest first
EMBED_ROUNDS = 20  # batches in one embed_memory job


async def queue_index(queue: JobQueue, organization_id: uuid.UUID, gmail_id: str) -> uuid.UUID:
    return await queue.enqueue(
        INDEX_MAIL,
        {"gmail_id": gmail_id},
        organization_id=organization_id,
        dedupe_key=f"{INDEX_MAIL}:{organization_id}:{gmail_id}",
        max_attempts=5,
    )


def email_text(m: GmailMessage, own_address: str = "") -> str:
    """The email as it is searched. Links into this app are left out: some of them
    (onboarding, portal resets) let whoever holds them in."""
    names = ", ".join(a.file_name for a in m.attachments)
    who = f"{m.from_name} <{m.from_address}>" if m.from_name else m.from_address
    head = [f"From: {who}"]
    if m.to:
        head.append(f"To: {m.to[:500]}")
    head += [f"Date: {m.received_at:%Y-%m-%d}", f"Subject: {m.subject}"]
    if names:
        head.append(f"Attachments: {names}")
    text = "\n".join(head) + "\n\n" + m.text
    return re.sub(re.escape(own_address) + r"\S*", "[link]", text) if own_address else text


def was_sent(m: GmailMessage) -> bool:
    return "SENT" in m.label_ids and "INBOX" not in m.label_ids


class MailIndexer:
    def __init__(
        self,
        gateway: ChannelGateway,
        sessions: async_sessionmaker[AsyncSession],
        embedder: Embedder | None,
        *,
        max_bytes: int,
        frontend_url: str = "",
    ) -> None:
        self._frontend = frontend_url.rstrip("/")
        self._gateway = gateway
        self._sessions = sessions
        self._embedder = embedder
        self._max_bytes = max_bytes

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        org_id = job.organization_id
        gmail_id = str(job.payload["gmail_id"])
        async with self._gateway.directory() as d:
            conn = await d.connection(org_id, Channel.GMAIL)
            if conn is None or conn.connected_by_user_id is None:
                return  # disconnected since: nothing to read with
            owner, mailbox = conn.connected_by_user_id, conn.external_account
        async with self._sessions() as db:
            store = MailStore(db)
            if await store.has(org_id, gmail_id) is None:
                mail = await self._read(
                    GmailClient(self._gateway.clients.workspace.api(owner)), gmail_id, mailbox
                )
                if mail is not None:
                    message, item = mail
                    await store.add(org_id, item)
                    if was_sent(message):  # the reader never sees what the company sends
                        await self._estimate(store, org_id, message, item)
            await self.embed_batch(store, org_id)

    async def store_past(
        self, org_id: uuid.UUID, gmail: GmailClient, gmail_id: str, mailbox: str
    ) -> datetime | None:
        """An email from before (history.py); when it was received, or None if gone.
        Its vectors come later, from the embed_memory job."""
        mail = await self._read(gmail, gmail_id, mailbox)
        if mail is None:
            return None
        message, item = mail
        async with self._sessions() as db:
            store = MailStore(db)
            if await store.add(org_id, item) is not None:
                await self._estimate(store, org_id, message, item)
        return as_utc(item.received_at)

    async def _estimate(
        self, store: MailStore, org_id: uuid.UUID, m: GmailMessage, item: NewMail
    ) -> None:
        """Kind, number and amount of the invoices in a past or sent email."""
        org = await store.db.get(Organization, org_id)
        if org is None:
            return
        base_currency = org.base_currency
        files = item.pieces[1:]
        texts = files or ([("email", m.text)] if invoice_in_body(m.subject, m.text) else [])
        sent = was_sent(m)
        party = m.from_name or m.from_address
        if sent:
            party = ", ".join(name or address for name, address in getaddresses([m.to]))
        for file_name, body in texts:
            found = estimate(body, sent=sent, base_currency=base_currency)
            if found is None:
                continue
            await store.add_fact(
                org_id,
                NewFact(
                    gmail_id=item.gmail_id,
                    thread_id=item.thread_id,
                    document_id=uuid.uuid5(org_id, f"{item.gmail_id}:{file_name}"),
                    file_name=file_name,
                    kind=found.kind,
                    counterparty=party,
                    number=found.number,
                    issue_date=None,
                    amount=found.amount,
                    currency=found.currency,
                    summary=m.subject,
                    subject=m.subject,
                    sender=m.from_address,
                    received_at=m.received_at,
                    estimated=True,
                ),
            )

    async def _read(
        self, gmail: GmailClient, gmail_id: str, mailbox: str
    ) -> tuple[GmailMessage, NewMail] | None:
        try:
            with channel_errors():
                m = await gmail.message(gmail_id)
                pieces = [("email", email_text(m, self._frontend))]
                for a in m.attachments:
                    if not readable(a.file_name, a.mime_type) or a.size_bytes > self._max_bytes:
                        continue
                    content = await gmail.attachment(m.id, a.attachment_id)
                    # In a thread: a long PDF would hold up every request meanwhile.
                    body = await asyncio.to_thread(file_text, content, a.file_name, a.mime_type)
                    if body.strip():
                        pieces.append((a.file_name, body))
        except ChannelFailure as exc:
            if "not found" in exc.message.lower():
                return None  # deleted before we got to it
            raise JobError(exc.message, retryable=exc.retryable) from exc
        return m, NewMail(
            mailbox=mailbox,
            gmail_id=m.id,
            thread_id=m.thread_id,
            sender=m.from_address,
            sender_name=m.from_name,
            subject=m.subject,
            received_at=m.received_at,
            attachment_names=[a.file_name for a in m.attachments],
            pieces=pieces,
        )

    async def embed_all(self, job: ClaimedJob) -> None:
        """The `embed_memory` job: vectors for everything that waits for one. What
        is left after EMBED_ROUNDS, the poller queues again."""
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        async with self._sessions() as db:
            store = MailStore(db)
            for _ in range(EMBED_ROUNDS):
                if not await self.embed_batch(store, job.organization_id):
                    return

    async def embed_batch(self, store: MailStore, org_id: uuid.UUID) -> bool:
        """Vectors for the newest pieces that have none. False when nothing is left
        (or can be done)."""
        if self._embedder is None:
            return False
        waiting = await store.unembedded(org_id, EMBED_BATCH)
        if not waiting:
            return False
        try:
            vectors = await self._embedder.embed([p.text for p in waiting], "document")
        except EmbedError as exc:
            if exc.retryable:
                raise JobError(str(exc), retryable=True) from exc
            logger.warning(
                "memory embeddings refused; search uses words only", extra={"error": str(exc)}
            )
            return False
        await store.save_vectors(waiting, vectors)
        return len(waiting) == EMBED_BATCH
