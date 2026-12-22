"""The Inbox: messages from every channel, for people (plan §8.4).

Managers see every message; other members see the messages they sent. A
draft from a message is confirmed through the normal finance API (with its
validation and approval rules); `resolve` then records what it became.
"""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from app.core.errors import ConflictError, NotFoundError
from app.jobs.queue import JobQueue
from app.models.documents import Document
from app.models.messages import Message, MessageStatus
from app.services.channels.pipeline import enqueue_message, incoming_of
from app.services.finance.context import FinanceContext


class MessageFilter(StrEnum):
    INBOX = "inbox"  # needs a person: a draft to confirm, or a failure
    ALL = "all"
    IGNORED = "ignored"


class Resolution(StrEnum):
    DONE = "done"  # the draft was confirmed (or handled by hand)
    DISMISSED = "dismissed"


_INBOX = frozenset({MessageStatus.NEEDS_REVIEW, MessageStatus.FAILED})


@dataclass(frozen=True)
class MessageDetail:
    message: Message
    documents: list[Document]


class MessageService:
    def __init__(self, ctx: FinanceContext, *, viewer_email: str, queue: JobQueue | None) -> None:
        self._ctx = ctx
        self._org = ctx.organization_id
        self._viewer = viewer_email.lower()
        self._queue = queue

    def _visible(self, m: Message) -> bool:
        return self._ctx.is_manager or (m.member or "") == self._viewer

    async def search(self, *, show: MessageFilter = MessageFilter.ALL) -> list[Message]:
        def keep(m: Message) -> bool:
            if not self._visible(m):
                return False
            if show == MessageFilter.INBOX:
                return m.processing_status in _INBOX
            if show == MessageFilter.IGNORED:
                return m.processing_status == MessageStatus.IGNORED
            return m.processing_status != MessageStatus.IGNORED

        messages = filter(keep, await self._ctx.messages.list(self._org))
        return sorted(messages, key=lambda m: m.received_at, reverse=True)

    async def get(self, message_id: UUID) -> MessageDetail:
        message = await self._ctx.messages.get(self._org, message_id)
        if not self._visible(message):
            raise NotFoundError("Message not found.")
        ids = {a.document_id for a in message.attachments if a.document_id}
        documents = [d for d in await self._ctx.documents.list(self._org) if d.id in ids]
        return MessageDetail(message, documents)

    async def resolve(
        self,
        message_id: UUID,
        *,
        version: int,
        resolution: Resolution,
        record_entity: str | None = None,
        record_id: UUID | None = None,
    ) -> Message:
        async with self._ctx.lock(self._org):
            message = await self._current(message_id, version)
            if message.processing_status in (MessageStatus.RECEIVED, MessageStatus.PROCESSING):
                raise ConflictError("This message is still being processed.")
            status = MessageStatus.DONE if resolution == Resolution.DONE else MessageStatus.IGNORED
            return await self._ctx.messages.update(
                message.model_copy(
                    update={
                        "processing_status": status,
                        "record_entity": record_entity,
                        "record_id": record_id,
                    }
                ),
                expected_version=version,
            )

    async def reprocess(self, message_id: UUID, *, version: int) -> Message:
        """Run a failed message through the pipeline again."""
        if not self._ctx.is_manager:
            raise NotFoundError("Message not found.")
        async with self._ctx.lock(self._org):
            message = await self._current(message_id, version)
            if message.processing_status != MessageStatus.FAILED:
                raise ConflictError("Only failed messages can be processed again.")
            message = await self._ctx.messages.update(
                message.model_copy(
                    update={"processing_status": MessageStatus.RECEIVED, "processing_error": None}
                ),
                expected_version=version,
            )
        if self._queue is not None:
            await enqueue_message(self._queue, self._org, incoming_of(message))
        return message

    async def _current(self, message_id: UUID, version: int) -> Message:
        message = (await self.get(message_id)).message
        if message.version != version:
            raise ConflictError(
                "This message changed in the meantime. Reload and try again.",
                details={"expected_version": version, "actual_version": message.version},
            )
        return message
