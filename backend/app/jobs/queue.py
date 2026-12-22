"""A durable job queue on the platform database.

Delivery is at-least-once: a job is claimed with a lease, and if its worker
dies the lease expires and another worker runs it again. Handlers must
therefore be idempotent (re-check state before acting), which the document
processor is.

Claiming is a compare-and-set on (id, status, attempts), so two workers can
never both claim the same job, on SQLite or Postgres alike.
"""

import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utc_now
from app.db.models import Job, JobStatus

logger = logging.getLogger(__name__)

MAX_ERROR_LENGTH = 1000


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    kind: str
    organization_id: uuid.UUID | None
    payload: dict[str, Any]
    attempts: int  # including this one
    max_attempts: int


def backoff(attempts: int) -> timedelta:
    """5 s, 10 s, 20 s, ... capped at 5 minutes."""
    return timedelta(seconds=min(300, 5 * 2 ** max(attempts - 1, 0)))


class JobQueue:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory
        self._listeners: list[Callable[[], None]] = []

    def on_enqueue(self, listener: Callable[[], None]) -> None:
        """Called after each enqueue (an in-process worker uses it to wake up)."""
        self._listeners.append(listener)

    async def enqueue(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        organization_id: uuid.UUID | None = None,
        dedupe_key: str | None = None,
        max_attempts: int = 5,
        delay: timedelta | None = None,
    ) -> uuid.UUID:
        """Returns the job id. With a `dedupe_key` that already has a queued or
        running job, returns that job instead of adding another. `delay` holds
        the job back (a safety net that should normally find nothing to do).

        The partial unique index on active dedupe keys decides races: of two
        concurrent enqueues, the second insert fails and returns the first job."""
        for _ in range(3):
            async with self._sessions() as db:
                if dedupe_key and (active := await self._active(db, dedupe_key)) is not None:
                    return active
                job = Job(
                    kind=kind,
                    organization_id=organization_id,
                    payload=json.dumps(payload, sort_keys=True),
                    dedupe_key=dedupe_key,
                    max_attempts=max_attempts,
                    run_after=utc_now() + (delay or timedelta()),
                )
                db.add(job)
                try:
                    await db.commit()
                except IntegrityError:
                    if not dedupe_key:
                        raise
                    await db.rollback()
                    continue  # another enqueue won; return its job (or retry if it finished)
                job_id = job.id
            for listener in self._listeners:
                listener()
            return job_id
        raise RuntimeError(f"could not enqueue {kind!r} with dedupe key {dedupe_key!r}")

    @staticmethod
    async def _active(db: AsyncSession, dedupe_key: str) -> uuid.UUID | None:
        return await db.scalar(
            select(Job.id).where(
                Job.dedupe_key == dedupe_key,
                Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            )
        )

    async def requeue(self, job_id: uuid.UUID, *, organization_id: uuid.UUID) -> bool:
        """Run a FAILED job of this organisation again, from its first attempt.
        False if it is not a failed job of this organisation, or if a run with
        the same dedupe key is already waiting (that run will do the work)."""
        async with self._sessions() as db:
            try:
                result = await db.execute(
                    update(Job)
                    .where(
                        Job.id == job_id,
                        Job.organization_id == organization_id,
                        Job.status == JobStatus.FAILED,
                    )
                    .values(
                        status=JobStatus.QUEUED,
                        attempts=0,
                        run_after=utc_now(),
                        locked_until=None,
                        finished_at=None,
                    )
                )
                await db.commit()
            except IntegrityError:
                await db.rollback()
                return False
        if result.rowcount != 1:  # type: ignore[attr-defined]
            return False
        for listener in self._listeners:
            listener()
        return True

    async def claim(self, *, lease: timedelta) -> ClaimedJob | None:
        """The next due job, now RUNNING and leased to the caller; or None."""
        now = utc_now()
        async with self._sessions() as db:
            candidates = (
                await db.execute(
                    select(Job.id, Job.status, Job.attempts, Job.max_attempts)
                    .where(
                        or_(
                            and_(Job.status == JobStatus.QUEUED, Job.run_after <= now),
                            and_(Job.status == JobStatus.RUNNING, Job.locked_until < now),
                        )
                    )
                    .order_by(Job.run_after)
                    .limit(10)
                )
            ).all()
            for job_id, status, attempts, max_attempts in candidates:
                guard = (Job.id == job_id, Job.status == status, Job.attempts == attempts)
                if status == JobStatus.RUNNING and attempts >= max_attempts:
                    # Its worker died on the last attempt: give up rather than loop.
                    await db.execute(
                        update(Job)
                        .where(*guard)
                        .values(
                            status=JobStatus.FAILED,
                            finished_at=now,
                            locked_until=None,
                            last_error="The worker stopped while running this job.",
                        )
                    )
                    await db.commit()
                    continue
                result = await db.execute(
                    update(Job)
                    .where(*guard)
                    .values(
                        status=JobStatus.RUNNING,
                        attempts=attempts + 1,
                        locked_until=now + lease,
                        updated_at=now,
                    )
                )
                await db.commit()
                if result.rowcount != 1:  # type: ignore[attr-defined]
                    continue  # another worker won
                job = await db.get(Job, job_id, populate_existing=True)
                assert job is not None
                return ClaimedJob(
                    job.id,
                    job.kind,
                    job.organization_id,
                    json.loads(job.payload),
                    job.attempts,
                    job.max_attempts,
                )
        return None

    async def succeed(self, job: ClaimedJob) -> None:
        await self._finish(job, status=JobStatus.SUCCEEDED, error=None)

    async def fail(self, job: ClaimedJob, error: str, *, retryable: bool) -> bool:
        """Records a failure. Returns True if the job will be tried again."""
        if retryable and job.attempts < job.max_attempts:
            async with self._sessions() as db:
                await db.execute(
                    update(Job)
                    .where(Job.id == job.id)
                    .values(
                        status=JobStatus.QUEUED,
                        run_after=utc_now() + backoff(job.attempts),
                        locked_until=None,
                        last_error=error[:MAX_ERROR_LENGTH],
                    )
                )
                await db.commit()
            return True
        await self._finish(job, status=JobStatus.FAILED, error=error)
        return False

    async def _finish(self, job: ClaimedJob, *, status: JobStatus, error: str | None) -> None:
        now: datetime = utc_now()
        async with self._sessions() as db:
            await db.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(
                    status=status,
                    finished_at=now,
                    locked_until=None,
                    last_error=error[:MAX_ERROR_LENGTH] if error else None,
                )
            )
            await db.commit()
