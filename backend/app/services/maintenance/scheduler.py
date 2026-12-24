"""Maintenance jobs and the poller that schedules them.

Every hour the poller queues, per organisation with a spreadsheet:
- a backup when automatic backups are on and the last one is a week old;
- an integrity check when the last one is a day old;
- a Drive folder pass (a safety net: changes queue one themselves);
and, once a day per process, runs housekeeping. Jobs are deduplicated per
organisation, so several workers polling at once queue each only once.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import as_utc, utc_now
from app.db.models import BackupKind, IntegrityReport, Organization
from app.jobs.queue import ClaimedJob, JobQueue
from app.services.maintenance.backups import (
    AUTOMATIC_EVERY,
    BackupService,
    last_automatic_backup,
)
from app.services.maintenance.drive_events import queue_arrange
from app.services.maintenance.drive_folders import DriveFolders
from app.services.maintenance.housekeeping import Housekeeping
from app.services.maintenance.integrity import IntegrityService
from app.services.spreadsheet_service import SpreadsheetService

logger = logging.getLogger(__name__)

SPREADSHEET_BACKUP = "spreadsheet_backup"
INTEGRITY_CHECK = "integrity_check"
CHECK_EVERY = timedelta(days=1)
HOUSEKEEPING_EVERY = timedelta(days=1)


@dataclass
class Maintenance:
    """What a maintenance job needs for one organisation."""

    db: AsyncSession
    org: Organization
    backups: BackupService
    integrity: IntegrityService
    drive: DriveFolders
    spreadsheets: SpreadsheetService


MaintenanceOpener = Callable[[uuid.UUID], contextlib.AbstractAsyncContextManager[Maintenance]]


async def queue_backup(queue: JobQueue, organization_id: uuid.UUID) -> uuid.UUID:
    return await queue.enqueue(
        SPREADSHEET_BACKUP,
        {"organization_id": str(organization_id)},
        organization_id=organization_id,
        dedupe_key=f"backup:{organization_id}",
        max_attempts=3,
    )


async def queue_integrity_check(queue: JobQueue, organization_id: uuid.UUID) -> uuid.UUID:
    return await queue.enqueue(
        INTEGRITY_CHECK,
        {"organization_id": str(organization_id)},
        organization_id=organization_id,
        dedupe_key=f"integrity:{organization_id}",
        max_attempts=3,
    )


class BackupJob:
    def __init__(self, open_maintenance: MaintenanceOpener) -> None:
        self._open = open_maintenance

    async def __call__(self, job: ClaimedJob) -> None:
        async with self._open(uuid.UUID(job.payload["organization_id"])) as m:
            last = await m.backups.last_automatic(m.org.id)
            if last and utc_now() - as_utc(last) < AUTOMATIC_EVERY / 2:
                return  # another worker just made one
            await m.backups.create(m.org, BackupKind.AUTOMATIC)


class IntegrityJob:
    def __init__(self, open_maintenance: MaintenanceOpener) -> None:
        self._open = open_maintenance

    async def __call__(self, job: ClaimedJob) -> None:
        async with self._open(uuid.UUID(job.payload["organization_id"])) as m:
            await m.integrity.run(m.org)


class ArrangeDriveJob:
    def __init__(self, open_maintenance: MaintenanceOpener) -> None:
        self._open = open_maintenance
        # Organisations whose spreadsheet this process has already brought up
        # to the current schema: checked once per process (i.e. per deploy).
        self._upgraded: set[uuid.UUID] = set()

    async def __call__(self, job: ClaimedJob) -> None:
        async with self._open(uuid.UUID(job.payload["organization_id"])) as m:
            if m.org.id not in self._upgraded:
                await m.spreadsheets.upgrade(m.org)
                self._upgraded.add(m.org.id)
            await m.drive.arrange(m.org)


class MaintenancePoller:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        queue: JobQueue,
        housekeeping: Housekeeping,
        *,
        minutes: int = 60,
    ) -> None:
        self._sessions = sessions
        self._queue = queue
        self._housekeeping = housekeeping
        self._interval = minutes * 60
        self._last_housekeeping: datetime | None = None

    async def run_once(self, now: datetime | None = None) -> dict[str, int]:
        now = now or utc_now()
        queued = {"backups": 0, "checks": 0}
        async with self._sessions() as db:
            orgs = list(
                await db.scalars(
                    select(Organization).where(Organization.spreadsheet_id.is_not(None))
                )
            )
            reports = {
                r.organization_id: as_utc(r.checked_at)
                for r in await db.scalars(select(IntegrityReport))
            }
            for org in orgs:
                if org.automatic_backups:
                    # The first one a week after the organisation was created: a copy
                    # of a brand-new, empty spreadsheet is no backup, and restoring
                    # it by mistake empties the live sheet.
                    last = await last_automatic_backup(db, org.id) or org.created_at
                    if now - as_utc(last) >= AUTOMATIC_EVERY:
                        await queue_backup(self._queue, org.id)
                        queued["backups"] += 1
                if org.drive_folder_id:
                    await queue_arrange(self._queue, org.id, settle=False)
                checked = reports.get(org.id)
                if checked is None or now - checked >= CHECK_EVERY:
                    await queue_integrity_check(self._queue, org.id)
                    queued["checks"] += 1
        if self._last_housekeeping is None or now - self._last_housekeeping >= HOUSEKEEPING_EVERY:
            await self._housekeeping.run_once(now)
            self._last_housekeeping = now
        return queued

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("maintenance poll failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self._interval)
