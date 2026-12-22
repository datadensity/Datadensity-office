"""Uploaded documents (plan §5.2). The file itself lives in Google Drive; the
Documents tab holds its metadata, what the AI read, and what it is linked to."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.documents.extraction import DocumentType, Extraction
from app.models.base import BaseRecord


class DocumentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"  # dismissed by a person; kept for the audit trail


class ProcessingStatus(StrEnum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    NEEDS_REVIEW = "NEEDS_REVIEW"  # read; waiting for a person to confirm a record
    LINKED = "LINKED"  # a financial record was created from it, or linked by hand
    FAILED = "FAILED"


class LinkedEntity(StrEnum):
    EXPENSE = "expense"
    INVOICE = "invoice"


class Document(BaseRecord):
    status: DocumentStatus = DocumentStatus.ACTIVE
    file_name: str
    mime_type: str
    size_bytes: int
    sha256: str
    drive_file_id: str
    category: DocumentType | None = None  # the AI's classification
    processing_status: ProcessingStatus = ProcessingStatus.QUEUED
    linked_entity: LinkedEntity | None = None
    linked_id: UUID | None = None
    extraction: Extraction | None = None
    processing_error: str | None = None
    processed_at: datetime | None = None
    message_id: UUID | None = None  # the channel message it came with (Phase 8)
