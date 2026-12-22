"""Response and request bodies for /documents."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.documents.extraction import DocumentType, Extraction
from app.documents.review import ContactMatch, RecordRef, Review, Severity
from app.models.documents import Document, DocumentStatus, LinkedEntity, ProcessingStatus
from app.services.documents.service import DocumentDetail


class DocumentOut(BaseModel):
    id: UUID
    version: int
    status: DocumentStatus
    file_name: str
    mime_type: str
    size_bytes: int
    category: DocumentType | None
    processing_status: ProcessingStatus
    processing_error: str | None
    linked_entity: LinkedEntity | None
    linked_id: UUID | None
    created_at: datetime
    processed_at: datetime | None
    # A glance at what was read, for lists.
    summary: str | None
    counterparty: str | None
    document_number: str | None
    document_date: str | None
    total: str | None
    currency: str | None

    @classmethod
    def of(cls, d: Document) -> "DocumentOut":
        x = d.extraction
        counterparty = None
        if x:
            counterparty = (
                x.customer_name if x.document_type == DocumentType.SALES_INVOICE else x.vendor_name
            ) or None
        return cls(
            id=d.id,
            version=d.version,
            status=d.status,
            file_name=d.file_name,
            mime_type=d.mime_type,
            size_bytes=d.size_bytes,
            category=d.category,
            processing_status=d.processing_status,
            processing_error=d.processing_error,
            linked_entity=d.linked_entity,
            linked_id=d.linked_id,
            created_at=d.created_at,
            processed_at=d.processed_at,
            summary=(x.summary or None) if x else None,
            counterparty=counterparty,
            document_number=(x.document_number or None) if x else None,
            document_date=(x.issue_date or x.payment_date or None) if x else None,
            total=(x.total or x.amount_paid or None) if x else None,
            currency=(x.currency or None) if x else None,
        )


class IssueOut(BaseModel):
    code: str
    message: str
    severity: Severity
    field: str | None


class ContactMatchOut(BaseModel):
    id: UUID
    name: str
    reasons: list[str]
    exact: bool

    @classmethod
    def of(cls, m: ContactMatch | None) -> "ContactMatchOut | None":
        return cls(id=m.id, name=m.name, reasons=m.reasons, exact=m.exact) if m else None


class RecordRefOut(BaseModel):
    entity: str
    id: UUID
    label: str
    reasons: list[str]

    @classmethod
    def of(cls, r: RecordRef) -> "RecordRefOut":
        return cls(entity=r.entity, id=r.id, label=r.label, reasons=r.reasons)


class ReviewOut(BaseModel):
    issues: list[IssueOut]
    flagged_fields: list[str]  # fields with any issue, for highlighting
    vendor: ContactMatchOut | None
    customer: ContactMatchOut | None
    paid_invoice: RecordRefOut | None
    duplicates: list[RecordRefOut]

    @classmethod
    def of(cls, r: Review) -> "ReviewOut":
        return cls(
            issues=[IssueOut(**i.__dict__) for i in r.issues],
            flagged_fields=sorted({i.field for i in r.issues if i.field}),
            vendor=ContactMatchOut.of(r.vendor),
            customer=ContactMatchOut.of(r.customer),
            paid_invoice=RecordRefOut.of(r.paid_invoice) if r.paid_invoice else None,
            duplicates=[RecordRefOut.of(d) for d in r.duplicates],
        )


class ProposalOut(BaseModel):
    kind: str
    values: dict[str, Any]


class LinkedOut(BaseModel):
    entity: LinkedEntity
    id: UUID
    label: str


class DocumentDetailOut(BaseModel):
    document: DocumentOut
    extraction: Extraction | None
    review: ReviewOut | None
    proposal: ProposalOut | None
    linked: LinkedOut | None

    @classmethod
    def of(cls, v: DocumentDetail) -> "DocumentDetailOut":
        return cls(
            document=DocumentOut.of(v.document),
            extraction=v.document.extraction,
            review=ReviewOut.of(v.review) if v.review else None,
            proposal=ProposalOut(kind=v.proposal.kind.value, values=v.proposal.values)
            if v.proposal
            else None,
            linked=LinkedOut(entity=v.linked.entity, id=v.linked.id, label=v.linked.label)
            if v.linked
            else None,
        )


class LinkIn(BaseModel):
    entity: LinkedEntity
    record_id: UUID
    version: int = Field(description="The document version you last read.")
