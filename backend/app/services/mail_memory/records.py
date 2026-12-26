"""Documents in the company memory (D-056, D-058), and the import of the records
the app already had.

    process_document ─► a document was read ─► its text, and what the reader found
        came by email  ─► added to that email
        anything else  ─► an item of its own, linking to the Documents page
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.db.base import as_utc
from app.documents.extraction import DocumentType
from app.documents.review import parse_date
from app.integrations.file_text import file_text
from app.integrations.google_api import GoogleApiError
from app.jobs.worker import JobError
from app.models.documents import Document, DocumentStatus
from app.models.messages import Message, Source
from app.services.channels.gateway import ChannelFailure, channel_errors
from app.services.documents.processor import OrganizationHandle
from app.services.mail_memory.chats import message_item
from app.services.mail_memory.imports import Place, Step
from app.services.mail_memory.store import MailStore, NewFact, NewMail, item_key

logger = logging.getLogger(__name__)

BATCH = 10  # documents (each is downloaded from Drive)
MESSAGES = 200

OpenOrganization = Callable[[uuid.UUID], AbstractAsyncContextManager[OrganizationHandle]]


def document_key(document_id: uuid.UUID) -> str:
    return f"doc:{document_id}"


def _amount(*values: str) -> Decimal | None:
    for value in values:
        try:
            if value.strip():
                return Decimal(value.replace(",", "").strip())
        except InvalidOperation:
            continue
    return None


class DocumentMemory:
    """DocumentProcessor on_read: keeps a document once it is read."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], *, max_bytes: int) -> None:
        self._sessions = sessions
        self._max_bytes = max_bytes

    async def __call__(self, org: OrganizationHandle, doc: Document) -> None:
        message = None
        if doc.message_id is not None:
            message = await org.ctx.messages.get(org.ctx.organization_id, doc.message_id)
        await self.keep(org, doc, message)

    async def keep(self, org: OrganizationHandle, doc: Document, message: Message | None) -> None:
        by_email = message is not None and message.channel == Source.GMAIL
        key = (
            message.external_id.removeprefix("gmail:")
            if message is not None and by_email
            else document_key(doc.id)
        )
        fact = _fact(org, doc, message, key)
        found = _found(doc, fact)
        org_id = org.ctx.organization_id
        if by_email:
            async with self._sessions() as db:
                store = MailStore(db)
                if fact is not None:
                    await store.add_fact(org_id, fact)
                # A photo or scanned PDF has no text of its own: what was read is searchable.
                if found:
                    await store.add_piece(org_id, key, doc.file_name, found)
            return
        text = await self._text(org, doc)
        pieces = [("document", f"Document: {doc.file_name}\n{found}".strip())]
        if text.strip():
            pieces.append((doc.file_name, text))
        item = NewMail(
            mailbox="",
            gmail_id=key,
            thread_id="",
            sender=message.sender if message else "",
            sender_name=message.sender_name if message else "",
            subject=doc.file_name,
            received_at=_when(doc, message),
            attachment_names=[],
            pieces=pieces,
            source="document",
            place=message.channel.value.title() if message else "Uploaded",
            link=f"/documents/{doc.id}",
        )
        async with self._sessions() as db:
            store = MailStore(db)
            await store.replace_all(org_id, [item])
            if fact is not None:
                await store.add_fact(org_id, fact)

    async def _text(self, org: OrganizationHandle, doc: Document) -> str:
        if doc.mime_type != "application/pdf":
            return ""
        try:
            content = await org.store.get(doc.drive_file_id, max_bytes=self._max_bytes)
        except (GoogleApiError, AppError):  # e.g. deleted from Drive: what was read remains
            logger.info("document file not available", extra={"document_id": str(doc.id)})
            return ""
        return await asyncio.to_thread(file_text, content, doc.file_name, doc.mime_type)


def _issued(doc: Document) -> date | None:
    x = doc.extraction
    if x is None or not (x.issue_date or x.payment_date):
        return None
    try:
        return parse_date(x.issue_date or x.payment_date)
    except ValueError:
        return None


def _when(doc: Document, message: Message | None) -> datetime:
    """When it came in; for an upload, the date on it if it has one: a paper from
    2024 scanned today belongs to 2024 when a period is asked for."""
    if message is not None:
        return message.received_at
    issued = _issued(doc)
    return datetime.combine(issued, time(12), UTC) if issued else as_utc(doc.created_at)


def _fact(
    org: OrganizationHandle, doc: Document, message: Message | None, key: str
) -> NewFact | None:
    x = doc.extraction
    if x is None:
        return None
    sales = x.document_type == DocumentType.SALES_INVOICE
    return NewFact(
        gmail_id=key,
        thread_id=(message.thread_id if message else "") or "",
        document_id=doc.id,
        file_name=doc.file_name,
        kind=x.document_type.value,
        counterparty=(x.customer_name if sales else x.vendor_name) or x.vendor_name,
        number=x.document_number or x.payment_reference,
        issue_date=_issued(doc),
        amount=_amount(x.total, x.amount_paid),
        currency=(x.currency or org.base_currency).upper(),
        summary=x.summary,
        subject=(message.subject if message else "") or doc.file_name,
        sender=message.sender if message else "",
        received_at=_when(doc, message),
    )


def _found(doc: Document, fact: NewFact | None) -> str:
    if fact is None or doc.extraction is None:
        return ""
    return " · ".join(
        v
        for v in (
            doc.extraction.summary,
            fact.counterparty,
            fact.number and f"No. {fact.number}",
            fact.amount is not None and f"{fact.currency} {fact.amount}" or "",
            doc.extraction.issue_date,
        )
        if v
    )


class RecordsImport:
    """Documents and chat messages the app stored before the memory did, from the
    organisation's own spreadsheet and Drive. No AI call: a document that was read
    keeps its reading."""

    def __init__(
        self,
        open_organization: OpenOrganization,
        sessions: async_sessionmaker[AsyncSession],
        documents: DocumentMemory,
    ) -> None:
        self._open = open_organization
        self._sessions = sessions
        self._documents = documents

    async def __call__(self, place: Place) -> Step:
        try:
            with channel_errors():
                return await self._step(place)
        except ChannelFailure as exc:
            raise JobError(exc.message, retryable=exc.retryable) from exc
        except AppError as exc:  # the spreadsheet is missing or needs a repair
            raise JobError(exc.message, retryable=False) from exc

    async def _step(self, place: Place) -> Step:
        org_id = place.organization_id
        async with self._open(org_id) as org:
            messages = {m.id: m for m in await org.ctx.messages.list(org_id)}
            documents = [
                d for d in await org.ctx.documents.list(org_id) if d.status == DocumentStatus.ACTIVE
            ]
            chats = [m for m in messages.values() if m.channel != Source.GMAIL and m.content]
            async with self._sessions() as db:
                store = MailStore(db)
                keys = [item_key(m.external_id) for m in chats]
                keys += [document_key(d.id) for d in documents]
                known = set()
                for start in range(0, len(keys), 500):
                    known |= set(await store.known(org_id, keys[start : start + 500]))
                with_facts = await store.documents_known(org_id)
                new_chats = [m for m in chats if item_key(m.external_id) not in known][:MESSAGES]
                for m in new_chats:
                    await store.add(org_id, message_item(m))
            if new_chats:
                return Step({}, len(new_chats), reached=min(m.received_at for m in new_chats))

            waiting = []
            for d in documents:
                message = messages.get(d.message_id) if d.message_id else None
                if message is not None and message.channel == Source.GMAIL:
                    missing = d.extraction is not None and d.id not in with_facts
                else:
                    missing = document_key(d.id) not in known
                if missing:
                    waiting.append((d, message))
            for d, message in waiting[:BATCH]:
                await self._documents.keep(org, d, message)
            return Step(
                {},
                len(waiting[:BATCH]),
                done=len(waiting) <= BATCH,
                reached=min((d.created_at for d, _ in waiting[:BATCH]), default=None),
            )
