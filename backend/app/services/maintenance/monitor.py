"""Background job monitoring: what is waiting, what failed, and why."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import as_utc, utc_now
from app.db.models import Job, JobStatus

# Words for each job kind, shown to managers.
JOB_LABELS = {
    "process_document": "Read a document",
    "process_message": "Process a message",
    "execute_approval": "Apply an approved change",
    "notify_approval": "Send approval notices",
    "channel_decision": "Apply a decision from chat",
    "gmail_sync": "Check Gmail",
    "accounting_sync": "Send records to accounting",
    "spreadsheet_backup": "Back up the spreadsheet",
    "integrity_check": "Check the spreadsheet",
}

RECENT = timedelta(hours=24)
SHOW_FAILED_FOR = timedelta(days=30)
# A due job waiting longer than this means workers are down or overloaded.
BEHIND_AFTER = timedelta(minutes=10)


def label(kind: str) -> str:
    return JOB_LABELS.get(kind, kind.replace("_", " ").capitalize())


@dataclass(frozen=True)
class JobSummary:
    waiting: int
    running: int
    failed_recently: int
    oldest_waiting_seconds: int | None

    @property
    def behind(self) -> bool:
        return (self.oldest_waiting_seconds or 0) > BEHIND_AFTER.total_seconds()


class JobMonitor:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def summary(
        self, organization_id: uuid.UUID | None = None, now: datetime | None = None
    ) -> JobSummary:
        """For one organisation, or (None) for the whole deployment."""
        now = now or utc_now()
        scope = [Job.organization_id == organization_id] if organization_id else []

        async def count(*where) -> int:
            return (
                await self._db.scalar(select(func.count()).select_from(Job).where(*scope, *where))
                or 0
            )

        oldest = await self._db.scalar(
            select(func.min(Job.run_after)).where(
                *scope, Job.status == JobStatus.QUEUED, Job.run_after <= now
            )
        )
        return JobSummary(
            waiting=await count(Job.status == JobStatus.QUEUED, Job.run_after <= now),
            running=await count(Job.status == JobStatus.RUNNING),
            failed_recently=await count(
                Job.status == JobStatus.FAILED, Job.finished_at >= now - RECENT
            ),
            oldest_waiting_seconds=int((now - as_utc(oldest)).total_seconds()) if oldest else None,
        )

    async def failed(self, organization_id: uuid.UUID, limit: int = 50) -> list[Job]:
        rows = await self._db.scalars(
            select(Job)
            .where(
                Job.organization_id == organization_id,
                Job.status == JobStatus.FAILED,
                Job.finished_at >= utc_now() - SHOW_FAILED_FOR,
            )
            .order_by(Job.finished_at.desc())
            .limit(limit)
        )
        return list(rows)
