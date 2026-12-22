"""Associating documents with financial records (plan §5 deliverable).

A record points at its source document (`expense.document_id`,
`invoice.document_id`) and the document points back (`linked_entity`,
`linked_id`). The record's pointer is written first and is the source of truth:
if the back-link write fails, `DocumentService` repairs it on the next read.
"""

from uuid import UUID

from app.core.errors import ConflictError
from app.models.documents import Document, DocumentStatus, LinkedEntity, ProcessingStatus
from app.services.finance.context import FinanceContext


async def require_linkable(ctx: FinanceContext, document_id: UUID) -> Document:
    doc = await ctx.documents.get(ctx.organization_id, document_id)
    if doc.status == DocumentStatus.ARCHIVED:
        raise ConflictError("This document is archived. Restore it first.")
    if doc.linked_id is not None:
        raise ConflictError(
            "This document is already linked to a record.",
            details={"linked_entity": doc.linked_entity, "linked_id": str(doc.linked_id)},
        )
    return doc


async def mark_linked(
    ctx: FinanceContext, document_id: UUID, entity: LinkedEntity, record_id: UUID
) -> Document:
    """Write the back-link (re-reading, so a concurrent processing update
    doesn't make this fail on a stale version)."""
    doc = await ctx.documents.get(ctx.organization_id, document_id)
    if doc.linked_entity == entity and doc.linked_id == record_id:
        return doc
    return await ctx.documents.update(
        doc.model_copy(
            update={
                "linked_entity": entity,
                "linked_id": record_id,
                "processing_status": ProcessingStatus.LINKED,
            }
        ),
        expected_version=doc.version,
    )
