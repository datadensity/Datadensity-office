"""The pilot (plan §12): feedback from people using Datadensity office, and a usage
report the operator reads from the command line (D-039).

Both read only the platform database. Business records stay in each
organisation's spreadsheet and are not counted here.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utc_now
from app.db.models import (
    Feedback,
    FeedbackKind,
    Job,
    JobStatus,
    Organization,
    User,
)
from app.services.maintenance.monitor import label


class FeedbackService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def submit(
        self,
        user: User,
        organization_id: uuid.UUID,
        kind: FeedbackKind,
        message: str,
        page: str | None,
    ) -> Feedback:
        """The caller has checked membership (the organisation guard)."""
        entry = Feedback(
            organization_id=organization_id,
            user_id=user.id,
            kind=kind.value,
            message=message,
            page=page,
        )
        self._db.add(entry)
        await self._db.commit()
        return entry


@dataclass(frozen=True)
class FeedbackLine:
    created_at: datetime
    kind: str
    organization: str
    email: str | None
    page: str | None
    message: str


async def recent_feedback(db: AsyncSession, *, days: int) -> list[FeedbackLine]:
    since = utc_now() - timedelta(days=days)
    rows = await db.execute(
        select(Feedback, Organization.name, User.email)
        .join(Organization, Organization.id == Feedback.organization_id)
        .outerjoin(User, User.id == Feedback.user_id)
        .where(Feedback.created_at >= since)
        .order_by(Feedback.created_at.desc())
    )
    return [
        FeedbackLine(f.created_at, f.kind, org, email, f.page, f.message)
        for f, org, email in rows.all()
    ]


@dataclass
class JobCounts:
    succeeded: int = 0
    failed: int = 0


@dataclass
class UsageReport:
    days: int
    organizations: int
    with_spreadsheet: int
    users: int
    active_users: int
    jobs: dict[str, JobCounts] = field(default_factory=dict)
    feedback: dict[str, int] = field(default_factory=dict)


async def usage_report(db: AsyncSession, *, days: int) -> UsageReport:
    """Counts for the last `days` days. Succeeded jobs are purged after 14 days
    (housekeeping), so longer periods undercount them."""
    since = utc_now() - timedelta(days=days)
    organizations = await db.scalar(select(func.count()).select_from(Organization)) or 0
    with_sheet = (
        await db.scalar(
            select(func.count())
            .select_from(Organization)
            .where(Organization.spreadsheet_id.is_not(None))
        )
        or 0
    )
    users = await db.scalar(select(func.count()).select_from(User)) or 0
    active = (
        await db.scalar(select(func.count()).select_from(User).where(User.last_seen_at >= since))
        or 0
    )
    report = UsageReport(days, organizations, with_sheet, users, active)

    finished = await db.execute(
        select(Job.kind, Job.status, func.count())
        .where(
            Job.status.in_([JobStatus.SUCCEEDED, JobStatus.FAILED]),
            Job.finished_at >= since,
        )
        .group_by(Job.kind, Job.status)
    )
    for kind, status, count in finished.all():
        counts = report.jobs.setdefault(label(kind), JobCounts())
        if status == JobStatus.SUCCEEDED:
            counts.succeeded += count
        else:
            counts.failed += count

    kinds = await db.execute(
        select(Feedback.kind, func.count())
        .where(Feedback.created_at >= since)
        .group_by(Feedback.kind)
    )
    report.feedback = {kind: count for kind, count in kinds.all()}
    return report
