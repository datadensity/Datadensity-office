"""The approval workflow (plan §7): submitting, deciding, executing, reviewing.

Every state-changing call runs under the organisation's write lock and names
the version of the request (or record) the person last read, so a decision
always applies to exactly what they reviewed. Order of writes, chosen so that
a failure part-way leaves a state the workflow refuses rather than one it
trusts by mistake:
- submit:  request first (pinned to the version the submit will produce), then
           the record. A repeated submit with the same record version finds the
           request (idempotency key) and finishes moving the record.
- reject / withdraw: record back to draft first, then the request. If the
           request write fails, its pinned version no longer matches and any
           later approval is refused as outdated.
- approve: the request (APPROVED), a delayed backup job, then execution.
"""

import contextlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from app.approvals.checks import (
    Check,
    SourceReview,
    expense_checks,
    expense_missing,
    invoice_checks,
    invoice_missing,
    source_review,
)
from app.approvals.policy import (
    ApprovalPolicy,
    Approver,
    may_approve,
    require_decider,
    why_not_decide,
)
from app.approvals.workflow import FINAL, OPEN, TO_EXECUTE, advance, step
from app.core.errors import ConflictError, PermissionDeniedError
from app.db.base import utc_now
from app.finance.lifecycle import InvalidTransition
from app.jobs.queue import JobQueue
from app.models.approvals import (
    ApprovalEntity,
    ApprovalRequest,
    ApprovalStatus,
    Decision,
    Step,
)
from app.models.contacts import Customer
from app.models.documents import Document
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.services.accounting.events import AFTER_APPROVAL, queue_sync
from app.services.approvals.execution import ExecutionFailed, Outcome, execute, outcome, schedule
from app.services.approvals.targets import TARGETS, Loaded
from app.services.channels.events import ApprovalEvent, announce
from app.services.finance.context import FinanceContext

logger = logging.getLogger(__name__)

S = ApprovalStatus


class ApprovalOutdated(ConflictError):
    code = "approval_outdated"


class Filter(StrEnum):
    OPEN = "open"  # waiting for a decision
    EXECUTION = "execution"  # approved, not applied yet (failed or interrupted)
    CLOSED = "closed"  # completed, rejected, withdrawn, superseded
    APPROVED = "approved"  # approved, whether applied yet or not
    REJECTED = "rejected"
    ALL = "all"


_GROUPS: dict[Filter, frozenset[ApprovalStatus]] = {
    Filter.OPEN: OPEN,
    Filter.EXECUTION: TO_EXECUTE,
    Filter.CLOSED: FINAL | {S.COMPLETED},
    Filter.APPROVED: TO_EXECUTE | {S.COMPLETED},
    Filter.REJECTED: frozenset({S.REJECTED}),
    Filter.ALL: frozenset(S),
}


@dataclass(frozen=True)
class Allowed:
    """What the current person may do with a request, and why not."""

    approve: bool = False
    reject: bool = False
    withdraw: bool = False
    retry: bool = False
    reason: str | None = None  # why they can't decide, when it's open


@dataclass(frozen=True)
class ApprovalView:
    request: ApprovalRequest
    loaded: Loaded | None  # None if the record can't be read
    changed: bool  # the record no longer matches what was reviewed
    checks: list[Check] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    source: SourceReview | None = None
    allowed: Allowed = Allowed()


class ApprovalService:
    def __init__(
        self,
        ctx: FinanceContext,
        person: Approver,
        policy: ApprovalPolicy,
        queue: JobQueue | None = None,
    ) -> None:
        self.ctx = ctx
        self._org = ctx.organization_id
        self._person = person
        self._policy = policy
        self._queue = queue

    # --- Reads ------------------------------------------------------------------------

    async def search(
        self, *, group: Filter = Filter.ALL, entity_id: UUID | None = None
    ) -> list[ApprovalRequest]:
        wanted = _GROUPS[group]
        requests = [
            r
            for r in await self.ctx.approvals.list(self._org)
            if r.status in wanted and (entity_id is None or r.entity_id == entity_id)
        ]
        return sorted(requests, key=lambda r: r.submitted_at, reverse=True)

    async def get(self, request_id: UUID) -> ApprovalView:
        request = await self.ctx.approvals.get(self._org, request_id)
        target = TARGETS[request.entity]
        try:
            loaded: Loaded | None = await target.load(self.ctx, request.entity_id)
        except Exception:
            logger.warning("approval record unreadable", exc_info=True)
            loaded = None
        changed = loaded is None or loaded.snapshot.fingerprint != request.fingerprint
        if loaded and request.status in OPEN:
            changed = changed or loaded.record.version != request.entity_version
        view = ApprovalView(request, loaded, changed, allowed=self._allowed(request))
        if loaded is None:
            return view
        checks, missing = await self._review(loaded)
        return ApprovalView(
            request,
            loaded,
            changed,
            checks=checks,
            missing=missing,
            source=source_review(loaded.record, await self._document(loaded)),
            allowed=view.allowed,
        )

    # --- Submitting -------------------------------------------------------------------

    async def submit(
        self, entity: ApprovalEntity, entity_id: UUID, *, version: int
    ) -> ApprovalRequest:
        """Send a draft for approval, pinned to the version it becomes."""
        target = TARGETS[entity]
        key = f"approval:{entity}:{entity_id}:{version}"
        async with self.ctx.lock(self._org):
            request = await self.ctx.approvals.existing(self._org, key)
            loaded = await target.load(self.ctx, entity_id)
            record = loaded.record
            if request is not None:  # a repeat: finish moving the record if needed
                if record.version == version and record.status == "DRAFT":
                    await target.move(self.ctx, record, "submit")
                return request
            _check_version(record, version, entity)
            if record.status != "DRAFT":
                raise InvalidTransition(
                    f"Only draft {entity}s can be submitted for approval.",
                    details={"status": record.status},
                )
            now = utc_now()
            request = await self.ctx.approvals.create(
                ApprovalRequest(
                    organization_id=self._org,
                    operation=target.operation,
                    entity=entity,
                    entity_id=entity_id,
                    entity_version=record.version + 1,  # after the move below
                    fingerprint=loaded.snapshot.fingerprint,
                    summary=loaded.snapshot.summary,
                    payload=loaded.snapshot.payload,
                    proposed_by=self._person.actor,
                    submitted_at=now,
                    source=record.source,
                    history=[Step(at=now, actor=self._person.actor, status=S.PENDING_APPROVAL)],
                ),
                idempotency_key=key,
            )
            await target.move(self.ctx, record, "submit")
        await announce(self._queue, self._org, request.id, ApprovalEvent.SUBMITTED)
        return request

    # --- Deciding ---------------------------------------------------------------------

    async def approve(
        self, request_id: UUID, *, version: int, note: str | None = None
    ) -> ApprovalRequest:
        async with self.ctx.lock(self._org):
            request = await self._current(request_id, version)
            require_decider(self._person, request.proposed_by, self._policy)
            advance(request.status, S.APPROVED)
            await self._require_unchanged(request)
            request = await self._save(
                step(
                    request,
                    S.APPROVED,
                    self._person.actor,
                    note,
                    decision=Decision.APPROVED,
                    decided_by=self._person.actor,
                    decided_at=utc_now(),
                )
            )
            await schedule(self._queue, self.ctx, request.id)
            request = await self._execute_now(request)
        await announce(self._queue, self._org, request.id, ApprovalEvent.DECIDED)
        # Approved records go to the accounting software (no-op when none is connected).
        await queue_sync(self._queue, self._org, delay=AFTER_APPROVAL)
        return request

    async def approve_record(
        self, entity: ApprovalEntity, entity_id: UUID, *, version: int
    ) -> ApprovalRequest:
        """'Approve' on a record page: submit a draft and approve it at once, or
        approve the open request of a submitted record. Same rules as above."""
        async with self.ctx.lock(self._org):
            record = (await TARGETS[entity].load(self.ctx, entity_id)).record
            _check_version(record, version, entity)
            if record.status == "DRAFT":
                require_decider(self._person, self._person.actor, self._policy)
                request = await self.submit(entity, entity_id, version=version)
            else:
                open_requests = await self.search(group=Filter.OPEN, entity_id=entity_id)
                if not open_requests:
                    raise InvalidTransition(
                        f"This {entity} is not waiting for approval.",
                        details={"status": record.status},
                    )
                request = open_requests[0]
            return await self.approve(request.id, version=request.version)

    async def reject(self, request_id: UUID, *, version: int, reason: str) -> ApprovalRequest:
        async with self.ctx.lock(self._org):
            request = await self._current(request_id, version)
            require_decider(self._person, request.proposed_by, self._policy)
            advance(request.status, S.REJECTED)
            await self._reopen_record(request)
            request = await self._save(
                step(
                    request,
                    S.REJECTED,
                    self._person.actor,
                    reason,
                    decision=Decision.REJECTED,
                    decided_by=self._person.actor,
                    decided_at=utc_now(),
                    reason=reason,
                )
            )
        await announce(self._queue, self._org, request.id, ApprovalEvent.DECIDED)
        return request

    async def withdraw(
        self, request_id: UUID, *, version: int, reason: str | None = None
    ) -> ApprovalRequest:
        """Take a request back before a decision: by its submitter, or by an
        approver who wants to edit the record (it returns to draft)."""
        async with self.ctx.lock(self._org):
            request = await self._current(request_id, version)
            if not self._may_withdraw(request):
                raise PermissionDeniedError("Only the submitter or an approver can withdraw this.")
            advance(request.status, S.WITHDRAWN)
            await self._reopen_record(request)
            request = await self._save(
                step(request, S.WITHDRAWN, self._person.actor, reason, reason=reason)
            )
        await announce(self._queue, self._org, request.id, ApprovalEvent.DECIDED)
        return request

    async def retry(self, request_id: UUID, *, version: int) -> ApprovalRequest:
        """Run the execution of an approved request again."""
        if not may_approve(self._person.role, self._policy):
            raise PermissionDeniedError("Only approvers can retry an execution.")
        async with self.ctx.lock(self._org):
            request = await self._current(request_id, version)
            if request.status not in TO_EXECUTE:
                raise ConflictError("Only approved requests that haven't completed can be retried.")
            await schedule(self._queue, self.ctx, request.id)
            return await self._execute_now(request)

    # --- Internals --------------------------------------------------------------------

    async def _current(self, request_id: UUID, version: int) -> ApprovalRequest:
        request = await self.ctx.approvals.get(self._org, request_id)
        if request.version != version:
            raise ConflictError(
                "This request changed since you opened it. Reload and review it again.",
                details={"expected_version": version, "actual_version": request.version},
            )
        return request

    async def _save(self, request: ApprovalRequest) -> ApprovalRequest:
        # `request` came from `step`, a copy of the stored one: its version is
        # still the stored version, which is what the update expects.
        return await self.ctx.approvals.update(request, expected_version=request.version)

    async def _require_unchanged(self, request: ApprovalRequest) -> None:
        """Refuse a decision on a record that is no longer what was reviewed,
        marking the request superseded so nobody can approve it later."""
        loaded = await TARGETS[request.entity].load(self.ctx, request.entity_id)
        if outcome(request, loaded) == Outcome.APPLIED:
            return
        reason = f"The {request.entity} changed after it was submitted. Submit it again."
        await self._save(step(request, S.SUPERSEDED, self._person.actor, reason, reason=reason))
        raise ApprovalOutdated(reason, details={"request_id": str(request.id)})

    async def _reopen_record(self, request: ApprovalRequest) -> None:
        """Back to draft, so it can be edited and submitted again; only if it
        is still the reviewed version (otherwise there is nothing to reopen)."""
        target = TARGETS[request.entity]
        loaded = await target.load(self.ctx, request.entity_id)
        if outcome(request, loaded) == Outcome.APPLIED:
            await target.move(self.ctx, loaded.record, "return_to_draft")

    async def _execute_now(self, request: ApprovalRequest) -> ApprovalRequest:
        try:
            return await execute(self.ctx, request.id)
        except ExecutionFailed:
            # Recorded on the request; the backup job retries it.
            with contextlib.suppress(Exception):
                return await self.ctx.approvals.get(self._org, request.id)
            return request

    def _may_withdraw(self, request: ApprovalRequest) -> bool:
        return request.proposed_by == self._person.actor or may_approve(
            self._person.role, self._policy
        )

    def _allowed(self, request: ApprovalRequest) -> Allowed:
        if request.status in OPEN:
            reason = why_not_decide(self._person, request.proposed_by, self._policy)
            return Allowed(
                approve=reason is None,
                reject=reason is None,
                withdraw=self._may_withdraw(request),
                reason=reason,
            )
        if request.status in TO_EXECUTE:
            return Allowed(retry=may_approve(self._person.role, self._policy))
        return Allowed()

    async def _review(self, loaded: Loaded) -> tuple[list[Check], list[str]]:
        record, today = loaded.record, self.ctx.today()
        if isinstance(record, Invoice):
            customer = loaded.party if isinstance(loaded.party, Customer) else None
            others: Sequence[Invoice] = await self.ctx.invoices.list(self._org)
            return invoice_checks(record, customer, others, today), invoice_missing(customer)
        assert isinstance(record, Expense)
        expenses = await self.ctx.expenses.list(self._org)
        return expense_checks(record, loaded.party, expenses, today), expense_missing(record)

    async def _document(self, loaded: Loaded) -> Document | None:
        document_id = loaded.record.document_id
        if document_id is None:
            return None
        try:
            return await self.ctx.documents.get(self._org, document_id)
        except Exception:
            return None


def _check_version(record: Invoice | Expense, version: int, entity: str) -> None:
    if record.version != version:
        raise ConflictError(
            f"This {entity} was changed by someone else. Reload and try again.",
            details={"expected_version": version, "actual_version": record.version},
        )
