"""Removes what is no longer needed, once a day: ended sessions, finished jobs
and old idempotency keys. Business records are never touched."""

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utc_now
from app.db.models import IdempotencyKey, Job, JobStatus
from app.services.session_service import SessionService

logger = logging.getLogger(__name__)

KEEP_SUCCEEDED_JOBS = timedelta(days=14)
KEEP_FAILED_JOBS = timedelta(days=90)
KEEP_IDEMPOTENCY_KEYS = timedelta(days=30)


class Housekeeping:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        session_ttl: timedelta,
        session_idle: timedelta,
    ) -> None:
        self._sessions = sessions
        self._ttl = session_ttl
        self._idle = session_idle

    async def run_once(self, now: datetime | None = None) -> dict[str, int]:
        now = now or utc_now()
        async with self._sessions() as db:
            removed = {
                "sessions": await SessionService(db, self._ttl, self._idle).purge_expired(now),
                "jobs": await _rowcount(
                    db,
                    delete(Job).where(
                        (
                            (Job.status == JobStatus.SUCCEEDED)
                            & (Job.finished_at < now - KEEP_SUCCEEDED_JOBS)
                        )
                        | (
                            (Job.status == JobStatus.FAILED)
                            & (Job.finished_at < now - KEEP_FAILED_JOBS)
                        )
                    ),
                ),
                "idempotency_keys": await _rowcount(
                    db,
                    delete(IdempotencyKey).where(
                        IdempotencyKey.created_at < now - KEEP_IDEMPOTENCY_KEYS
                    ),
                ),
            }
            await db.commit()
        logger.info("housekeeping done", extra=removed)
        return removed


async def _rowcount(db: AsyncSession, statement) -> int:
    result = await db.execute(statement)
    return result.rowcount or 0  # type: ignore[attr-defined]
