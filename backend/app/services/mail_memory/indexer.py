"""Filling the mail memory (D-056).

    gmail_sync ─► index_mail job per new email ─► text of the email and of its PDFs
        ─► pieces in mail_chunks ─► vectors (when a Voyage key is set)
    process_document ─► (a document that came by email was read) ─► mail_facts

Only mail that arrives after the mailbox is connected: the sync never goes back
further than its first two days. Nothing here is billed by Anthropic; the
document reader already reads attached documents for the Documents page, and
mail_facts copies what it found.
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Channel
from app.documents.extraction import DocumentType
from app.documents.review import parse_date
from app.integrations.gmail import GmailClient, GmailMessage
from app.integrations.pdf_text import pdf_text
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.mail_memory.text import Embedder, EmbedError
from app.models.documents import Document
from app.models.messages import Source
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.documents.processor import OrganizationHandle
from app.services.mail_memory.store import MailStore, NewFact, NewMail

logger = logging.getLogger(__name__)

INDEX_MAIL = "index_mail"
EMBED_BATCH = 256  # pieces given vectors per job, the new email's first


async def queue_index(queue: JobQueue, organization_id: uuid.UUID, gmail_id: str) -> uuid.UUID:
    return await queue.enqueue(
        INDEX_MAIL,
        {"gmail_id": gmail_id},
        organization_id=organization_id,
        dedupe_key=f"{INDEX_MAIL}:{organization_id}:{gmail_id}",
        max_attempts=5,
    )


def email_text(m: GmailMessage) -> str:
    names = ", ".join(a.file_name for a in m.attachments)
    who = f"{m.from_name} <{m.from_address}>" if m.from_name else m.from_address
    head = [
        f"From: {who}",
        f"Date: {m.received_at:%Y-%m-%d}",
        f"Subject: {m.subject}",
    ]
    if names:
        head.append(f"Attachments: {names}")
    return "\n".join(head) + "\n\n" + m.text


class MailIndexer:
    def __init__(
        self,
        gateway: ChannelGateway,
        sessions: async_sessionmaker[AsyncSession],
        embedder: Embedder | None,
        *,
        max_bytes: int,
    ) -> None:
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
                    await store.add(org_id, mail)
            await self._embed(store, org_id)

    async def _read(self, gmail: GmailClient, gmail_id: str, mailbox: str) -> NewMail | None:
        try:
            with channel_errors():
                m = await gmail.message(gmail_id)
                pieces = [("email", email_text(m))]
                for a in m.attachments:
                    pdf = a.mime_type == "application/pdf" or a.file_name.lower().endswith(".pdf")
                    if not pdf or a.size_bytes > self._max_bytes:
                        continue
                    body = pdf_text(await gmail.attachment(m.id, a.attachment_id))
                    if body.strip():
                        pieces.append((a.file_name, body))
        except ChannelFailure as exc:
            if "not found" in exc.message.lower():
                return None  # deleted before we got to it
            raise JobError(exc.message, retryable=exc.retryable) from exc
        return NewMail(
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

    async def _embed(self, store: MailStore, org_id: uuid.UUID) -> None:
        """Vectors for pieces that have none: this email's, and any left from before
        the key was set or from a failed attempt."""
        if self._embedder is None:
            return
        waiting = await store.unembedded(org_id, EMBED_BATCH)
        if not waiting:
            return
        try:
            vectors = await self._embedder.embed([p.text for p in waiting], "document")
        except EmbedError as exc:
            if exc.retryable:
                raise JobError(str(exc), retryable=True) from exc
            logger.warning(
                "mail embeddings refused; search uses words only", extra={"error": str(exc)}
            )
            return
        await store.save_vectors(waiting, vectors)


# --- What the reader found in emailed documents ---------------------------------------

Sessions = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def _amount(*values: str) -> Decimal | None:
    for value in values:
        try:
            if value.strip():
                return Decimal(value.replace(",", "").strip())
        except InvalidOperation:
            continue
    return None


class MailFacts:
    """Called by the document job after a document is read (DocumentProcessor
    on_read). Records the facts of documents that came with an email."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def __call__(self, org: OrganizationHandle, doc: Document) -> None:
        if doc.message_id is None or doc.extraction is None:
            return
        ctx = org.ctx
        message = await ctx.messages.get(ctx.organization_id, doc.message_id)
        if message.channel != Source.GMAIL:
            return
        x = doc.extraction
        sales = x.document_type == DocumentType.SALES_INVOICE
        try:
            issued = (
                parse_date(x.issue_date or x.payment_date)
                if (x.issue_date or x.payment_date)
                else None
            )
        except ValueError:
            issued = None
        gmail_id = message.external_id.removeprefix("gmail:")
        fact = NewFact(
            gmail_id=gmail_id,
            thread_id=message.thread_id or "",
            document_id=doc.id,
            file_name=doc.file_name,
            kind=x.document_type.value,
            counterparty=(x.customer_name if sales else x.vendor_name) or x.vendor_name,
            number=x.document_number or x.payment_reference,
            issue_date=issued,
            amount=_amount(x.total, x.amount_paid),
            currency=(x.currency or org.base_currency).upper(),
            summary=x.summary,
            subject=message.subject,
            sender=message.sender,
            received_at=message.received_at,
        )
        found = " · ".join(
            v
            for v in (
                x.summary,
                fact.counterparty,
                fact.number and f"No. {fact.number}",
                fact.amount is not None and f"{fact.currency} {fact.amount}" or "",
                x.issue_date,
            )
            if v
        )
        async with self._sessions() as db:
            store = MailStore(db)
            await store.add_fact(ctx.organization_id, fact)
            # A photo or scanned PDF has no text of its own: make what was read searchable.
            if found:
                await store.add_piece(ctx.organization_id, gmail_id, doc.file_name, found)
