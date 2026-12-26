"""The `process_message` job: one pipeline for every channel (plan §8.4).

    webhook / Gmail sync ─► IncomingMessage (job payload)
        ─► store the Message once (keyed by the channel's id)      RECEIVED
        ─► who sent it: a member, or someone else                  PROCESSING
        ─► each file ─► a Document, read by the document job
        ─► a member's text ─► the copilot: draft or answer
        ─► answer in the same conversation (Slack, WhatsApp)
        ─► NEEDS_REVIEW (a draft waits in the Inbox) | DONE | IGNORED

Idempotent (jobs run at least once): the message is found again by its
external id, files already filed keep their document, and a finished message
is left alone. Nothing is written to the books here; a draft becomes a record
only when a person confirms it (D-026, D-030).
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any

from app.channels.incoming import IncomingMessage
from app.channels.rules import clean_slack_text, is_document
from app.copilot.understanding import COMMANDS, CopilotModel, Intent
from app.core.errors import DomainValidationError
from app.db.base import utc_now
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.mail_memory.query import MailSearcher
from app.models.messages import (
    Attachment,
    Message,
    MessageIntent,
    MessageStatus,
    SenderKind,
    Source,
)
from app.services.channels.connections import Member
from app.services.channels.gateway import ChannelFailure, ChannelGateway, describe
from app.services.copilot import CopilotService, CopilotUnavailableError
from app.services.documents.processor import OrganizationHandle
from app.services.documents.service import DocumentService, DuplicateDocument
from app.services.organization_service import MANAGERS

logger = logging.getLogger(__name__)

PROCESS_MESSAGE = "process_message"
CHANNELS_ACTOR = "system:channels"
MAX_ATTEMPTS = 6

OpenAs = Callable[[uuid.UUID, str], AbstractAsyncContextManager[OrganizationHandle]]

FINISHED = frozenset({MessageStatus.NEEDS_REVIEW, MessageStatus.DONE, MessageStatus.IGNORED})


def message_key(external_id: str) -> str:
    return f"message:{external_id}"


async def enqueue_message(
    queue: JobQueue, organization_id: uuid.UUID, incoming: IncomingMessage
) -> uuid.UUID:
    return await queue.enqueue(
        PROCESS_MESSAGE,
        incoming.model_dump(mode="json"),
        organization_id=organization_id,
        dedupe_key=message_key(incoming.external_id),
        max_attempts=MAX_ATTEMPTS,
    )


def incoming_of(message: Message) -> IncomingMessage:
    """Rebuild the job payload from a stored message (to process it again)."""
    return IncomingMessage(
        channel=message.channel,
        external_id=message.external_id,
        sender=message.sender,
        sender_name=message.sender_name,
        subject=message.subject,
        content=message.content,
        thread_id=message.thread_id,
        received_at=message.received_at,
        attachments=message.attachments,
        reply_to=message.reply_to,
    )


@dataclass(frozen=True)
class Outcome:
    status: MessageStatus
    intent: MessageIntent
    summary: str
    reply: str = ""
    draft: dict[str, Any] | None = None


class MessagePipeline:
    def __init__(
        self,
        open_organization: OpenAs,
        gateway: ChannelGateway,
        copilot: CopilotModel,
        queue: JobQueue,
        *,
        frontend_url: str,
        max_bytes: int,
        mail: MailSearcher | None = None,
    ) -> None:
        self._mail = mail
        self._open = open_organization
        self._gateway = gateway
        self._copilot = copilot
        self._queue = queue
        self._frontend = frontend_url.rstrip("/")
        self._max_bytes = max_bytes

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        incoming = IncomingMessage.model_validate(job.payload)
        org_id = job.organization_id
        last_attempt = job.attempts >= job.max_attempts
        member = await self._identify(org_id, incoming)
        actor = member.actor if member else CHANNELS_ACTOR
        async with self._open(org_id, actor) as org:
            message = await self._store(org, incoming, member)
            if message.processing_status in FINISHED:
                return
            try:
                await self._process(org, message, member)
            except JobError as exc:
                await self._fail(
                    org, message.id, exc.message, final=last_attempt or not exc.retryable
                )
                raise
            except Exception as exc:
                await self._fail(org, message.id, describe(exc), final=last_attempt)
                raise

    # --- Steps ------------------------------------------------------------------------

    async def _identify(self, org_id: uuid.UUID, incoming: IncomingMessage) -> Member | None:
        try:
            return await self._gateway.identify(org_id, incoming.channel, incoming.sender)
        except ChannelFailure as exc:
            raise JobError(exc.message, retryable=exc.retryable) from exc

    async def _store(
        self, org: OrganizationHandle, incoming: IncomingMessage, member: Member | None
    ) -> Message:
        ctx = org.ctx
        key = message_key(incoming.external_id)
        async with ctx.lock(ctx.organization_id):
            existing = await ctx.messages.existing(ctx.organization_id, key)
            if existing is not None:
                return existing
            return await ctx.messages.create(
                Message(
                    organization_id=ctx.organization_id,
                    channel=incoming.channel,
                    source=incoming.channel.value,
                    external_id=incoming.external_id,
                    sender=incoming.sender,
                    sender_name=incoming.sender_name or (member.name if member else ""),
                    sender_kind=SenderKind.MEMBER if member else SenderKind.EXTERNAL,
                    member=member.email if member else None,
                    subject=incoming.subject,
                    content=incoming.content,
                    thread_id=incoming.thread_id,
                    received_at=incoming.received_at,
                    attachments=incoming.attachments,
                    reply_to=incoming.reply_to,
                ),
                idempotency_key=key,
            )

    async def _process(
        self, org: OrganizationHandle, message: Message, member: Member | None
    ) -> None:
        message = await self._update(org, message, processing_status=MessageStatus.PROCESSING)
        message = await self._file_attachments(org, message)
        outcome = await self._understand(org, message, member)
        reply_error = None
        if outcome.reply:
            try:
                await self._gateway.reply(
                    message.organization_id, message.channel, message.reply_to, outcome.reply
                )
            except ChannelFailure as exc:
                # The work is done; a lost answer is noted, not retried (it could repeat).
                reply_error = f"Couldn't answer on {message.channel.value}: {exc.message}"
                logger.warning("channel reply failed", extra={"message_id": str(message.id)})
        await self._update(
            org,
            message,
            processing_status=outcome.status,
            intent=outcome.intent,
            summary=outcome.summary,
            reply=outcome.reply,
            draft=outcome.draft,
            processing_error=reply_error,
            processed_at=utc_now(),
        )
        logger.info(
            "message processed",
            extra={
                "message_id": str(message.id),
                "channel": message.channel.value,
                "intent": outcome.intent.value,
                "status": outcome.status.value,
            },
        )

    async def _file_attachments(self, org: OrganizationHandle, message: Message) -> Message:
        """Each readable file becomes a Document (read by its own job). Progress is
        saved per file, so a retry continues where it stopped."""
        documents = DocumentService(
            org.ctx,
            org.store,
            self._queue,
            organization_name=org.name,
            max_bytes=self._max_bytes,
        )
        for index, a in enumerate(message.attachments):
            if a.document_id is not None or a.error is not None:
                continue
            if not is_document(a.file_name, a.mime_type):
                filed = a.model_copy(update={"error": "Not a PDF, JPEG or PNG; not filed."})
            else:
                try:
                    content = await self._gateway.fetch(message.organization_id, message.channel, a)
                except ChannelFailure as exc:
                    if exc.retryable:
                        raise JobError(exc.message, retryable=True) from exc
                    filed = a.model_copy(update={"error": f"Couldn't download it: {exc.message}"})
                else:
                    filed = await self._file(documents, message, a, content)
            attachments = list(message.attachments)
            attachments[index] = filed
            message = await self._update(org, message, attachments=attachments)
        return message

    async def _file(
        self, documents: DocumentService, message: Message, a: Attachment, content: bytes
    ) -> Attachment:
        try:
            doc = await documents.upload(
                content, a.file_name, source=message.channel.value, message_id=message.id
            )
        except DuplicateDocument as exc:
            return a.model_copy(
                update={"document_id": uuid.UUID(exc.details["document_id"]), "error": None}
            )
        except DomainValidationError as exc:
            return a.model_copy(update={"error": exc.message})
        return a.model_copy(
            update={"document_id": doc.id, "mime_type": doc.mime_type, "size_bytes": doc.size_bytes}
        )

    async def _understand(
        self, org: OrganizationHandle, message: Message, member: Member | None
    ) -> Outcome:
        filed = [a for a in message.attachments if a.document_id is not None]
        files_note = _files_note(filed, self._frontend)
        text = message.content
        if message.channel == Source.SLACK:
            text = clean_slack_text(text)
        if message.channel == Source.GMAIL and message.subject:
            text = f"{message.subject}\n\n{text}".strip()

        if member is None:
            # Only members give instructions; anyone else can only send documents.
            if filed:
                return Outcome(MessageStatus.DONE, MessageIntent.DOCUMENTS, files_note)
            reply = ""
            if message.channel != Source.GMAIL:
                reply = (
                    f"I can only take instructions from members of {org.name}. If you are one, "
                    "link this account in Datadensity office under Settings → Your channels."
                )
            return Outcome(
                MessageStatus.IGNORED, MessageIntent.NOT_FINANCE, "Not from a member.", reply
            )

        # Gmail: a member's email with files is a document drop, not a chat.
        if not text or (message.channel == Source.GMAIL and filed):
            if filed:
                return Outcome(MessageStatus.DONE, MessageIntent.DOCUMENTS, files_note, files_note)
            return Outcome(MessageStatus.IGNORED, MessageIntent.NOT_FINANCE, "Nothing to do.")

        copilot = CopilotService(
            org.ctx,
            self._copilot,
            organization_name=org.name,
            mail=self._mail,
            mail_allowed=member.role in MANAGERS,
            # In a Slack channel the answer is read by everyone there.
            private=message.channel != Source.SLACK
            or message.reply_to.get("channel", "").startswith("D"),
        )
        try:
            answer = await copilot.ask(text[:2000], [])
        except CopilotUnavailableError as exc:
            raise JobError(exc.message, retryable=True) from exc

        prefix = f"{files_note} " if filed else ""
        if answer.draft is not None and answer.intent in COMMANDS:
            link = f"{self._frontend}/inbox/{message.id}"
            reply = f"{prefix}{answer.reply} Review and confirm it in Datadensity office: {link}"
            return Outcome(
                MessageStatus.NEEDS_REVIEW,
                MessageIntent.INSTRUCTION,
                f"Drafted: {answer.draft.title}",
                reply,
                answer.draft.data(),
            )
        if answer.intent in (Intent.QUESTION, Intent.FIND_RECORDS):
            return Outcome(
                MessageStatus.DONE,
                MessageIntent.QUESTION,
                "Answered a question.",
                f"{prefix}{answer.reply}",
            )
        if filed:
            return Outcome(MessageStatus.DONE, MessageIntent.DOCUMENTS, files_note, files_note)
        return Outcome(
            MessageStatus.DONE, MessageIntent.UNCLEAR, "Asked for more detail.", answer.reply
        )

    # --- Bookkeeping ------------------------------------------------------------------

    async def _fail(
        self, org: OrganizationHandle, message_id: uuid.UUID, error: str, *, final: bool
    ) -> None:
        ctx = org.ctx
        try:
            message = await ctx.messages.get(ctx.organization_id, message_id)
            if message.processing_status in FINISHED:
                return
            await self._update(
                org,
                message,
                processing_status=MessageStatus.FAILED if final else MessageStatus.RECEIVED,
                processing_error=error,
            )
        except Exception:
            logger.exception("could not record message failure")

    @staticmethod
    async def _update(org: OrganizationHandle, message: Message, **changes: Any) -> Message:
        ctx = org.ctx
        if "attachments" in changes:
            changes["attachment_count"] = len(changes["attachments"])
        async with ctx.lock(ctx.organization_id):
            current = await ctx.messages.get(ctx.organization_id, message.id)
            return await ctx.messages.update(
                current.model_copy(update=changes), expected_version=current.version
            )


def _files_note(filed: list[Attachment], frontend: str) -> str:
    if not filed:
        return ""
    names = ", ".join(a.file_name for a in filed[:3]) + ("…" if len(filed) > 3 else "")
    n = len(filed)
    return f"Filed {n} document{'s' if n != 1 else ''} for review ({names}): {frontend}/documents"
