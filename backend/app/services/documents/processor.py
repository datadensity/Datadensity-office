"""The `process_document` job: read an uploaded document with the AI.

Idempotent, as jobs are delivered at least once (jobs/queue.py): it re-reads
the document first and does nothing unless it is still waiting to be read.

    QUEUED -> PROCESSING -> NEEDS_REVIEW            (read; a person takes over)
                         -> QUEUED (retry) ... -> FAILED
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from uuid import UUID

from app.core.errors import AppError, NotFoundError
from app.db.base import utc_now
from app.documents.extraction import DocumentReader, ReadError
from app.integrations.google_api import GoogleNotFound, GoogleTransientError
from app.jobs.queue import ClaimedJob
from app.jobs.worker import JobError
from app.models.documents import Document, DocumentStatus, ProcessingStatus
from app.services.documents.store import DocumentStore
from app.services.finance.context import FinanceContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrganizationHandle:
    """What a background job needs to work on one organisation."""

    name: str
    base_currency: str
    ctx: FinanceContext
    store: DocumentStore


OpenOrganization = Callable[[uuid.UUID], AbstractAsyncContextManager[OrganizationHandle]]
# Told about each document once it is read (the mail memory's facts, D-056).
OnRead = Callable[[OrganizationHandle, Document], Awaitable[None]]


class DocumentProcessor:
    def __init__(
        self,
        open_organization: OpenOrganization,
        reader: DocumentReader,
        *,
        max_bytes: int,
        on_read: OnRead | None = None,
    ) -> None:
        self._open = open_organization
        self._reader = reader
        self._max_bytes = max_bytes
        self._on_read = on_read

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        document_id = UUID(job.payload["document_id"])
        last_attempt = job.attempts >= job.max_attempts
        async with self._open(job.organization_id) as org:
            try:
                await self._process(org, document_id)
            except JobError as exc:
                await self._record_failure(
                    org, document_id, exc.message, final=last_attempt or not exc.retryable
                )
                raise
            except Exception as exc:
                message = exc.message if isinstance(exc, AppError) else "Unexpected error"
                await self._record_failure(org, document_id, message, final=last_attempt)
                raise

    async def _process(self, org: OrganizationHandle, document_id: UUID) -> None:
        ctx = org.ctx
        try:
            doc = await ctx.documents.get(ctx.organization_id, document_id)
        except NotFoundError:
            raise JobError("The document no longer exists.", retryable=False) from None
        waiting = doc.processing_status in (ProcessingStatus.QUEUED, ProcessingStatus.PROCESSING)
        if doc.status != DocumentStatus.ACTIVE or doc.linked_id is not None or not waiting:
            logger.info("document needs no processing", extra={"document_id": str(doc.id)})
            return

        doc = await self._update(ctx, doc, processing_status=ProcessingStatus.PROCESSING)
        try:
            content = await org.store.get(doc.drive_file_id, max_bytes=self._max_bytes)
        except GoogleNotFound:
            raise JobError("The file was deleted from Google Drive.", retryable=False) from None
        except GoogleTransientError as exc:
            raise JobError(exc.message, retryable=True) from None

        try:
            extraction = await self._reader.read(
                content,
                doc.mime_type,
                organization_name=org.name,
                base_currency=org.base_currency,
            )
        except ReadError as exc:
            raise JobError(str(exc), retryable=exc.retryable) from None

        read = await self._update(
            ctx,
            await ctx.documents.get(ctx.organization_id, document_id),
            extraction=extraction,
            category=extraction.document_type,
            processing_status=ProcessingStatus.NEEDS_REVIEW,
            processing_error=None,
            processed_at=utc_now(),
        )
        logger.info(
            "document read",
            extra={"document_id": str(doc.id), "document_type": extraction.document_type.value},
        )
        if self._on_read is not None:
            try:  # the document is read and saved either way
                await self._on_read(org, read)
            except Exception:
                logger.exception("after-read step failed", extra={"document_id": str(doc.id)})

    async def _record_failure(
        self, org: OrganizationHandle, document_id: UUID, message: str, *, final: bool
    ) -> None:
        """FAILED after the last attempt; otherwise QUEUED with the reason, so the
        inbox shows that it is being retried."""
        ctx = org.ctx
        try:
            doc = await ctx.documents.get(ctx.organization_id, document_id)
            if doc.processing_status in (ProcessingStatus.NEEDS_REVIEW, ProcessingStatus.LINKED):
                return
            await self._update(
                ctx,
                doc,
                processing_status=ProcessingStatus.FAILED if final else ProcessingStatus.QUEUED,
                processing_error=message,
            )
        except Exception:
            logger.exception(
                "could not record document failure", extra={"document_id": str(document_id)}
            )

    @staticmethod
    async def _update(ctx: FinanceContext, doc: Document, **changes: object) -> Document:
        async with ctx.lock(ctx.organization_id):
            return await ctx.documents.update(
                doc.model_copy(update=changes), expected_version=doc.version
            )
