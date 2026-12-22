"""Documents: upload, list, review, link, archive (plan §5)."""

import logging
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID, uuid4

from app.core.errors import ConflictError, NotFoundError
from app.documents.files import CheckedFile, check_upload
from app.documents.proposal import Proposal, propose
from app.documents.review import Books, Review, review
from app.jobs.queue import JobQueue
from app.models.documents import Document, DocumentStatus, LinkedEntity, ProcessingStatus
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.services.documents.store import DocumentStore
from app.services.finance.context import FinanceContext
from app.services.finance.document_links import mark_linked

logger = logging.getLogger(__name__)

PROCESS_DOCUMENT = "process_document"


def process_job_key(document_id: UUID) -> str:
    return f"{PROCESS_DOCUMENT}:{document_id}"


class DuplicateDocument(ConflictError):
    code = "duplicate_document"


@dataclass(frozen=True)
class LinkedRecord:
    entity: LinkedEntity
    id: UUID
    label: str  # invoice number, or expense reference / date and amount


@dataclass(frozen=True)
class DocumentDetail:
    document: Document
    review: Review | None  # None until the document has been read
    proposal: Proposal | None  # None once linked or archived, or if nothing fits
    linked: LinkedRecord | None


class DocumentFilter(StrEnum):
    ACTIVE = "active"  # everything not archived
    INBOX = "inbox"  # needs a person: read but not linked, or failed
    ARCHIVED = "archived"


class DocumentService:
    def __init__(
        self,
        ctx: FinanceContext,
        store: DocumentStore,
        queue: JobQueue,
        *,
        organization_name: str,
        max_bytes: int,
    ) -> None:
        self._ctx = ctx
        self._org = ctx.organization_id
        self._store = store
        self._queue = queue
        self._org_name = organization_name
        self._max_bytes = max_bytes

    # --- Upload -----------------------------------------------------------------------

    async def upload(
        self,
        content: bytes,
        file_name: str | None,
        *,
        source: str = "upload",
        message_id: UUID | None = None,
    ) -> Document:
        """Validate, store in Drive, record, and queue for reading. `source` is
        'upload' or the channel a message brought it from (Phase 8)."""
        file = check_upload(content, file_name, max_bytes=self._max_bytes)
        async with self._ctx.lock(self._org):
            await self._refuse_duplicate(file)
            document_id = uuid4()
            drive_file_id = await self._store.put(document_id, file)
            doc = Document(
                id=document_id,
                organization_id=self._org,
                file_name=file.file_name,
                mime_type=file.mime_type,
                size_bytes=file.size_bytes,
                sha256=file.sha256,
                drive_file_id=drive_file_id,
                source=source,
                message_id=message_id,
            )
            try:
                saved = await self._ctx.documents.create(doc)
            except Exception:
                await self._store.discard(drive_file_id)
                raise
        await self._enqueue(saved.id)
        logger.info("document uploaded", extra={"document_id": str(saved.id)})
        return saved

    async def _refuse_duplicate(self, file: CheckedFile) -> None:
        for d in await self._ctx.documents.list(self._org):
            if d.sha256 == file.sha256 and d.status == DocumentStatus.ACTIVE:
                raise DuplicateDocument(
                    f"This file was already uploaded as {d.file_name!r}.",
                    details={"document_id": str(d.id), "file_name": d.file_name},
                )

    async def _enqueue(self, document_id: UUID) -> None:
        await self._queue.enqueue(
            PROCESS_DOCUMENT,
            {"document_id": str(document_id)},
            organization_id=self._org,
            dedupe_key=process_job_key(document_id),
        )

    # --- Reads ------------------------------------------------------------------------

    async def search(
        self, *, show: DocumentFilter = DocumentFilter.ACTIVE, q: str | None = None
    ) -> list[Document]:
        def keep(d: Document) -> bool:
            if show == DocumentFilter.ARCHIVED:
                if d.status != DocumentStatus.ARCHIVED:
                    return False
            elif d.status == DocumentStatus.ARCHIVED:
                return False
            if show == DocumentFilter.INBOX and d.processing_status not in (
                ProcessingStatus.NEEDS_REVIEW,
                ProcessingStatus.FAILED,
            ):
                return False
            if q:
                x = d.extraction
                haystack = [d.file_name]
                if x:
                    haystack += [x.vendor_name, x.customer_name, x.document_number, x.summary]
                return any(q.casefold() in h.casefold() for h in haystack)
            return True

        docs = await self._ctx.documents.list(self._org)
        return sorted(filter(keep, docs), key=lambda d: d.created_at, reverse=True)

    async def get(self, document_id: UUID) -> Document:
        return await self._ctx.documents.get(self._org, document_id)

    async def detail(self, document_id: UUID) -> DocumentDetail:
        doc = await self.get(document_id)
        ctx = self._ctx
        expenses = await ctx.expenses.list(self._org)
        invoices = await ctx.invoices.list(self._org)
        doc = await self._repair_link(doc, expenses, invoices)

        linked = None
        if doc.linked_entity == LinkedEntity.EXPENSE:
            e = next((e for e in expenses if e.id == doc.linked_id), None)
            if e:
                label = e.reference or f"{e.expense_date} · {e.total} {e.currency}"
                linked = LinkedRecord(LinkedEntity.EXPENSE, e.id, label)
        elif doc.linked_entity == LinkedEntity.INVOICE:
            i = next((i for i in invoices if i.id == doc.linked_id), None)
            if i:
                linked = LinkedRecord(LinkedEntity.INVOICE, i.id, i.invoice_number)

        if doc.extraction is None:
            return DocumentDetail(doc, None, None, linked)
        others = [
            (d.id, d.file_name, d.extraction)
            for d in await ctx.documents.list(self._org)
            if d.id != doc.id and d.extraction and d.status == DocumentStatus.ACTIVE
        ]
        books = Books(
            organization_name=self._org_name,
            vendors=await ctx.vendors.list(self._org),
            customers=await ctx.customers.list(self._org),
            invoices=invoices,
            expenses=expenses,
            documents=others,
        )
        result = review(doc.extraction, books)
        open_for_records = doc.status == DocumentStatus.ACTIVE and doc.linked_id is None
        proposal = propose(doc.extraction, result) if open_for_records else None
        return DocumentDetail(doc, result, proposal, linked)

    async def _repair_link(
        self, doc: Document, expenses: list[Expense], invoices: list[Invoice]
    ) -> Document:
        """A record names this document but the back-link write was lost: fix it."""
        if doc.linked_id is not None:
            return doc
        for entity, records in ((LinkedEntity.EXPENSE, expenses), (LinkedEntity.INVOICE, invoices)):
            record = next((r for r in records if r.document_id == doc.id), None)
            if record is not None:
                async with self._ctx.lock(self._org):
                    return await mark_linked(self._ctx, doc.id, entity, record.id)
        return doc

    async def content(self, document_id: UUID) -> tuple[Document, bytes]:
        doc = await self.get(document_id)
        return doc, await self._store.get(doc.drive_file_id, max_bytes=doc.size_bytes + 1024)

    # --- Changes ----------------------------------------------------------------------

    async def reprocess(self, document_id: UUID) -> Document:
        """Read the document again (after a failure, or to refresh a reading)."""
        async with self._ctx.lock(self._org):
            doc = await self.get(document_id)
            if doc.status == DocumentStatus.ARCHIVED:
                raise ConflictError("Restore the document before reading it again.")
            if doc.linked_id is not None:
                raise ConflictError("This document is already linked to a record.")
            if doc.processing_status != ProcessingStatus.QUEUED:
                doc = await self._ctx.documents.update(
                    doc.model_copy(
                        update={
                            "processing_status": ProcessingStatus.QUEUED,
                            "processing_error": None,
                        }
                    ),
                    expected_version=doc.version,
                )
        await self._enqueue(doc.id)
        return doc

    async def set_archived(self, document_id: UUID, archived: bool, *, version: int) -> Document:
        async with self._ctx.lock(self._org):
            doc = await self.get(document_id)
            self._check_version(doc, version)
            status = DocumentStatus.ARCHIVED if archived else DocumentStatus.ACTIVE
            if doc.status == status:
                return doc
            if archived and doc.linked_id is not None:
                raise ConflictError(
                    "Linked documents stay with their record and can't be archived."
                )
            return await self._ctx.documents.update(
                doc.model_copy(update={"status": status}), expected_version=version
            )

    async def link(
        self, document_id: UUID, entity: LinkedEntity, record_id: UUID, *, version: int
    ) -> Document:
        """Attach the document to an existing expense or invoice."""
        async with self._ctx.lock(self._org):
            doc = await self.get(document_id)
            self._check_version(doc, version)
            if doc.status == DocumentStatus.ARCHIVED:
                raise ConflictError("Restore the document before linking it.")
            if doc.linked_id is not None:
                raise ConflictError("This document is already linked to a record.")
            repo = self._ctx.expenses if entity == LinkedEntity.EXPENSE else self._ctx.invoices
            try:
                record = await repo.get(self._org, record_id)
            except NotFoundError:
                raise NotFoundError(f"That {entity.value} doesn't exist.") from None
            if record.document_id not in (None, doc.id):
                raise ConflictError(f"That {entity.value} already has a document attached.")
            if record.document_id is None:
                await repo.update(  # type: ignore[call-arg]
                    record.model_copy(update={"document_id": doc.id}),
                    expected_version=record.version,
                )
            return await mark_linked(self._ctx, doc.id, entity, record.id)

    @staticmethod
    def _check_version(doc: Document, version: int) -> None:
        if doc.version != version:
            raise ConflictError(
                "This document was changed in the meantime. Reload and try again.",
                details={"expected_version": version, "actual_version": doc.version},
            )
