"""Executing an approved request, exactly once (plan §7.4, decisions.md D-027).

Safety, and how it is kept:
- Execution lock: the whole execution runs under the organisation's write
  lock (Postgres advisory lock across processes). A request found EXECUTING
  while holding the lock was therefore abandoned by a process that died, and
  is resumed.
- No duplicate execution: the record must still be at the reviewed version
  and content. If a previous attempt already applied the change (crash after
  the record write, before COMPLETED was saved), that is recognised and the
  request is completed without writing again.
- Record changed: the approval no longer applies; the request is SUPERSEDED.
- Failure: the request becomes EXECUTION_FAILED with the reason. A delayed
  background job (`execute_approval`) retries with backoff; an approver can
  retry by hand.
- Audit: every request and record write appends an AuditLog row, and the
  request's history names each step and who took it.
"""

import contextlib
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from enum import StrEnum
from uuid import UUID

from app.approvals.workflow import FINAL, TO_EXECUTE, InvalidApprovalStep, step
from app.core.errors import AppError
from app.db.base import utc_now
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.models.approvals import ApprovalRequest, ApprovalStatus
from app.services.accounting.events import queue_sync
from app.services.approvals.targets import TARGETS, Loaded
from app.services.documents.processor import OrganizationHandle
from app.services.finance.context import FinanceContext
from app.storage.locks import LockTimeout

logger = logging.getLogger(__name__)

EXECUTE_APPROVAL = "execute_approval"
# The backup job runs this long after an approval; normally it finds it done.
SAFETY_DELAY = timedelta(seconds=60)
MAX_JOB_ATTEMPTS = 8  # backoff 5 s … 5 min: about 10 minutes in all

S = ApprovalStatus


class ExecutionFailed(Exception):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable


class Outcome(StrEnum):
    APPLIED = "applied"
    ALREADY_APPLIED = "already_applied"
    CHANGED = "changed"


def outcome(request: ApprovalRequest, loaded: Loaded) -> Outcome:
    """Whether the reviewed change can be applied to the record as it is now."""
    record = loaded.record
    same_content = loaded.snapshot.fingerprint == request.fingerprint
    if not same_content:
        return Outcome.CHANGED
    if record.version == request.entity_version and record.status == "PENDING_APPROVAL":
        return Outcome.APPLIED
    if record.version == request.entity_version + 1 and record.status == "APPROVED":
        return Outcome.ALREADY_APPLIED
    return Outcome.CHANGED


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, LockTimeout):
        return True
    if isinstance(exc, AppError):
        return exc.status_code >= 500  # 4xx: retrying the same thing won't help
    return True  # timeouts, Google outages, anything unexpected


def _message(exc: Exception) -> str:
    text = exc.message if isinstance(exc, AppError) else "Unexpected error while applying it."
    return text[:500]


async def execute(ctx: FinanceContext, request_id: UUID) -> ApprovalRequest:
    """Apply an approved request. Returns the request as saved last; raises
    ExecutionFailed (after recording it) if the change could not be applied."""
    org = ctx.organization_id
    async with ctx.lock(org):
        request = await ctx.approvals.get(org, request_id)
        if request.status == S.COMPLETED or request.status in FINAL:
            return request
        if request.status not in TO_EXECUTE:
            raise InvalidApprovalStep(
                "Only approved requests can be executed.", details={"status": request.status}
            )
        resumed = request.status == S.EXECUTING
        request = await ctx.approvals.update(
            step(
                request,
                S.EXECUTING,
                ctx.actor,
                "Resuming an interrupted attempt." if resumed else None,
                attempts=request.attempts + 1,
                execution_error=None,
            ),
            expected_version=request.version,
        )
        target = TARGETS[request.entity]
        try:
            loaded = await target.load(ctx, request.entity_id)
            result = outcome(request, loaded)
            if result == Outcome.APPLIED:
                await target.move(ctx, loaded.record, "approve")
        except Exception as exc:
            message = _message(exc)
            logger.warning(
                "approval execution failed",
                extra={"request_id": str(request_id), "attempt": request.attempts},
                exc_info=not isinstance(exc, AppError),
            )
            with contextlib.suppress(Exception):  # the job retries from EXECUTING anyway
                request = await ctx.approvals.update(
                    step(request, S.EXECUTION_FAILED, ctx.actor, message, execution_error=message),
                    expected_version=request.version,
                )
            raise ExecutionFailed(message, retryable=_retryable(exc)) from exc

        if result == Outcome.CHANGED:
            reason = (
                f"The {request.entity} changed after it was approved; "
                "the approval no longer applies."
            )
            return await ctx.approvals.update(
                step(request, S.SUPERSEDED, ctx.actor, reason, reason=reason),
                expected_version=request.version,
            )
        note = "Applied by an earlier attempt." if result == Outcome.ALREADY_APPLIED else None
        return await ctx.approvals.update(
            step(request, S.COMPLETED, ctx.actor, note, executed_at=utc_now()),
            expected_version=request.version,
        )


async def schedule(queue: JobQueue | None, ctx: FinanceContext, request_id: UUID) -> None:
    """The backup job that finishes the execution if this process can't."""
    if queue is None:
        return
    try:
        await queue.enqueue(
            EXECUTE_APPROVAL,
            {"request_id": str(request_id)},
            organization_id=ctx.organization_id,
            dedupe_key=f"approval:{request_id}",
            max_attempts=MAX_JOB_ATTEMPTS,
            delay=SAFETY_DELAY,
        )
    except Exception:
        logger.warning("could not schedule approval execution", exc_info=True)


OpenOrganization = Callable[[UUID], AbstractAsyncContextManager[OrganizationHandle]]


class ApprovalExecutor:
    """The `execute_approval` job handler."""

    def __init__(self, open_organization: OpenOrganization, queue: JobQueue | None = None) -> None:
        self._open = open_organization
        self._queue = queue

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        request_id = UUID(job.payload["request_id"])
        async with self._open(job.organization_id) as org:
            try:
                request = await execute(org.ctx, request_id)
            except ExecutionFailed as exc:
                raise JobError(exc.message, retryable=exc.retryable) from exc
        if request.status == S.COMPLETED:
            await queue_sync(self._queue, job.organization_id)
