"""Approval requests (plan §7): one proposed operation on one exact record version.

A request pins the record it is about (`entity`, `entity_id`) to the version a
person reviewed (`entity_version`) and to a fingerprint of that version's
content. It is approved, rejected or withdrawn as a whole; once approved it is
executed exactly once (services/approvals/execution.py). The life cycle is in
`app/approvals/workflow.py`; `history` keeps every step for the audit trail.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.base import BaseRecord


class ApprovalStatus(StrEnum):
    # Intake states, used when a message or document becomes a proposal (Phase 8).
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    PROPOSED = "PROPOSED"
    # Review.
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    # Execution.
    EXECUTING = "EXECUTING"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    COMPLETED = "COMPLETED"
    # Not in the plan's diagram, needed to keep approvals honest (D-027):
    WITHDRAWN = "WITHDRAWN"  # taken back by the submitter, or by a reviewer to edit it
    SUPERSEDED = "SUPERSEDED"  # the record changed after review; the approval no longer applies


class Operation(StrEnum):
    APPROVE_INVOICE = "approve_invoice"
    APPROVE_EXPENSE = "approve_expense"


class ApprovalEntity(StrEnum):
    INVOICE = "invoice"
    EXPENSE = "expense"


class Decision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Step(BaseModel):
    """One entry of a request's history."""

    model_config = ConfigDict(frozen=True)

    at: datetime
    actor: str
    status: ApprovalStatus
    note: str | None = None


class ApprovalRequest(BaseRecord):
    status: ApprovalStatus = ApprovalStatus.PENDING_APPROVAL
    operation: Operation
    entity: ApprovalEntity
    entity_id: UUID
    entity_version: int  # the exact version that was reviewed
    fingerprint: str  # of the reviewed content (approvals/snapshot.py)
    summary: str  # "Invoice INV-00012 · ABC Technologies"
    payload: dict[str, Any] = Field(default_factory=dict)  # snapshot of what was reviewed
    proposed_by: str  # actor, e.g. "user:ada@example.com"
    submitted_at: datetime
    decision: Decision | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    reason: str | None = None  # why it was rejected, withdrawn or superseded
    executed_at: datetime | None = None
    execution_error: str | None = None
    attempts: int = 0  # execution attempts
    history: list[Step] = Field(default_factory=list)
