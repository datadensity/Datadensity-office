"""Accounting sync records (plan §3.2 AccountingSync tab, §10).

One row per Datadensity office record and provider: which record it is in the
accounting software (`external_ref`, the external ID mapping), whether it got
there, and a short history of attempts (the sync log). Business records
themselves are not touched by syncing (decisions.md D-033).
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.base import BaseRecord

MAX_HISTORY = 20


class SyncEntity(StrEnum):
    CUSTOMER = "customer"
    VENDOR = "vendor"
    INVOICE = "invoice"
    EXPENSE = "expense"


class SyncStatus(StrEnum):
    PENDING = "PENDING"  # being sent, or the outcome of the last send is unknown
    SYNCED = "SYNCED"
    FAILED = "FAILED"
    VOIDED = "VOIDED"  # cancelled in Datadensity office, voided (or deleted) there


class SyncStep(BaseModel):
    model_config = ConfigDict(frozen=True)

    at: datetime
    status: SyncStatus
    note: str | None = None


class SyncRecord(BaseRecord):
    provider: str
    entity: SyncEntity
    entity_id: UUID
    entity_version: int | None = None  # the record's version when it was sent
    external_ref: str | None = None  # the provider's id
    external_number: str | None = None  # the provider's number, for people
    sync_status: SyncStatus = SyncStatus.PENDING
    last_error: str | None = None
    synced_at: datetime | None = None
    attempts: int = 0
    # Refused attempts so far; part of the idempotency key, so a corrected
    # request is not answered with the refusal cached for the old one.
    failures: int = 0
    history: list[SyncStep] = Field(default_factory=list)
