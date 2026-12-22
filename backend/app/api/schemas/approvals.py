"""Approval requests over HTTP (plan §7)."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

from app.api.schemas.finance import ExpenseOut, InvoiceOut
from app.approvals.checks import Check, Confidence, Level, SourceReview
from app.finance.lifecycle import display_status
from app.models.approvals import ApprovalEntity, ApprovalRequest, ApprovalStatus, Decision, Step
from app.models.contacts import Customer, Vendor
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.services.approvals.service import Allowed, ApprovalView
from app.services.finance.expenses import ExpenseView
from app.services.finance.invoices import InvoiceView

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class DecisionIn(BaseModel):
    version: int = Field(description="The request version you reviewed.")
    note: Note | None = None


class RejectIn(BaseModel):
    version: int = Field(description="The request version you reviewed.")
    reason: Reason


class WithdrawIn(BaseModel):
    version: int
    reason: Note | None = None


class VersionOnly(BaseModel):
    version: int


class ApprovalOut(BaseModel):
    id: uuid.UUID
    version: int
    status: ApprovalStatus
    operation: str
    entity: ApprovalEntity
    entity_id: uuid.UUID
    entity_version: int
    summary: str
    counterparty: str | None
    currency: str | None
    total: str | None
    proposed_by: str
    submitted_at: datetime
    decision: Decision | None
    decided_by: str | None
    decided_at: datetime | None
    reason: str | None
    executed_at: datetime | None
    execution_error: str | None
    attempts: int
    source: str | None

    @classmethod
    def of(cls, r: ApprovalRequest) -> "ApprovalOut":
        p = r.payload
        return cls(
            id=r.id,
            version=r.version,
            status=r.status,
            operation=r.operation,
            entity=r.entity,
            entity_id=r.entity_id,
            entity_version=r.entity_version,
            summary=r.summary,
            counterparty=p.get("counterparty"),
            currency=p.get("currency"),
            total=p.get("total"),
            proposed_by=r.proposed_by,
            submitted_at=r.submitted_at,
            decision=r.decision,
            decided_by=r.decided_by,
            decided_at=r.decided_at,
            reason=r.reason,
            executed_at=r.executed_at,
            execution_error=r.execution_error,
            attempts=r.attempts,
            source=r.source,
        )


class StepOut(BaseModel):
    at: datetime
    actor: str
    status: ApprovalStatus
    note: str | None

    @classmethod
    def of(cls, s: Step) -> "StepOut":
        return cls(at=s.at, actor=s.actor, status=s.status, note=s.note)


class CheckOut(BaseModel):
    level: Level
    code: str
    message: str

    @classmethod
    def of(cls, c: Check) -> "CheckOut":
        return cls(level=c.level, code=c.code, message=c.message)


class SourceOut(BaseModel):
    document_id: str
    file_name: str
    summary: str
    uncertain_fields: list[str]
    differences: list[str]
    confidence: Confidence

    @classmethod
    def of(cls, s: SourceReview) -> "SourceOut":
        return cls(
            document_id=s.document_id,
            file_name=s.file_name,
            summary=s.summary,
            uncertain_fields=s.uncertain_fields,
            differences=s.differences,
            confidence=s.confidence,
        )


class AllowedOut(BaseModel):
    approve: bool
    reject: bool
    withdraw: bool
    retry: bool
    reason: str | None

    @classmethod
    def of(cls, a: Allowed) -> "AllowedOut":
        return cls(
            approve=a.approve, reject=a.reject, withdraw=a.withdraw, retry=a.retry, reason=a.reason
        )


class ApprovalDetailOut(ApprovalOut):
    payload: dict[str, Any]
    history: list[StepOut]
    # The record as it is now (None if it can't be read).
    invoice: InvoiceOut | None
    expense: ExpenseOut | None
    changed: bool  # the record no longer matches what was reviewed
    checks: list[CheckOut]
    missing: list[str]
    document: SourceOut | None  # the document it was read from, if any
    allowed: AllowedOut

    @classmethod
    def from_view(cls, v: ApprovalView, today: Any) -> "ApprovalDetailOut":
        invoice = expense = None
        if v.loaded is not None:
            record, party = v.loaded.record, v.loaded.party
            if isinstance(record, Invoice):
                customer = party if isinstance(party, Customer) else None
                invoice = InvoiceOut.of(
                    InvoiceView(record, customer, display_status(record, today), v.loaded.lines)  # type: ignore[arg-type]
                )
            elif isinstance(record, Expense):
                vendor = party if isinstance(party, Vendor) else None
                expense = ExpenseOut.of(ExpenseView(record, vendor, v.loaded.lines))  # type: ignore[arg-type]
        return cls(
            **ApprovalOut.of(v.request).model_dump(),
            payload=v.request.payload,
            history=[StepOut.of(s) for s in v.request.history],
            invoice=invoice,
            expense=expense,
            changed=v.changed,
            checks=[CheckOut.of(c) for c in v.checks],
            missing=v.missing,
            document=SourceOut.of(v.source) if v.source else None,
            allowed=AllowedOut.of(v.allowed),
        )
