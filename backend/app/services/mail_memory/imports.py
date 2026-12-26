"""Bringing the past into the company memory, step by step (D-058).

    connected / poller ─► memory_import job {source} ─► one small step ─► saved ─► next job

Each source (email, slack, records) has one row in memory_imports. A step reads a
handful of items, stores them, and saves where it got to together with the next
step's number, so an import survives restarts and never holds up live work for
long. The poller restarts an import whose job was lost, and looks again once a
day for what live events missed (Slack channels, documents).
"""

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import as_utc, utc_now
from app.db.models import Channel, ChannelConnection, MailChunk, MemoryImport, Organization
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.services.mail_memory.store import MailStore

logger = logging.getLogger(__name__)

MEMORY_IMPORT = "memory_import"
EMBED_MEMORY = "embed_memory"

EMAIL, SLACK, RECORDS = "email", "slack", "records"
RUNNING, DONE, STOPPED, FULL, ERROR = "running", "done", "stopped", "full", "error"

LOOK_AGAIN = timedelta(hours=24)
# Email needs no second look: its live sync continues from Gmail's own history.
LOOKED_AT_AGAIN = frozenset({SLACK, RECORDS})


@dataclass
class Step:
    """What one step did."""

    cursor: dict[str, Any]
    imported: int = 0
    done: bool = False
    reached: datetime | None = None


@dataclass(frozen=True)
class Place:
    """Where an import is, as its importer sees it."""

    organization_id: uuid.UUID
    account: str
    cursor: dict[str, Any] = field(default_factory=dict)


Importer = Callable[[Place], Awaitable[Step]]


class ImportStates:
    """The memory_imports rows, each change on its own short session."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], queue: JobQueue) -> None:
        self._sessions = sessions
        self._queue = queue

    async def all(self, org_id: uuid.UUID) -> list[MemoryImport]:
        async with self._sessions() as db:
            rows = await db.scalars(
                select(MemoryImport).where(MemoryImport.organization_id == org_id)
            )
            return sorted(rows, key=lambda r: r.source)

    async def get(self, org_id: uuid.UUID, source: str) -> MemoryImport | None:
        return next((r for r in await self.all(org_id) if r.source == source), None)

    async def _queue_step(self, row: MemoryImport) -> None:
        await self._queue.enqueue(
            MEMORY_IMPORT,
            {"source": row.source},
            organization_id=row.organization_id,
            dedupe_key=f"{MEMORY_IMPORT}:{row.organization_id}:{row.source}:{row.step}",
            max_attempts=5,
        )

    async def start(self, org_id: uuid.UUID, source: str, account: str = "") -> None:
        """From the beginning. What is already stored is skipped, not stored twice."""
        async with self._sessions() as db:
            row = await db.scalar(
                select(MemoryImport).where(
                    MemoryImport.organization_id == org_id, MemoryImport.source == source
                )
            )
            if row is None:
                row = MemoryImport(organization_id=org_id, source=source, step=0, imported=0)
                db.add(row)
            else:
                row.step += 1
                row.imported = 0
            row.account = account
            row.state = RUNNING
            row.cursor = "{}"
            row.reached = None
            row.error = None
            try:
                await db.commit()
            except IntegrityError:  # started at the same moment elsewhere
                return
        await self._queue_step(row)

    async def ensure(self, org_id: uuid.UUID, source: str, account: str = "") -> None:
        """Running if it should be: started if new or for another account, its next
        step queued if the job was lost, and looked at again after a day."""
        row = await self.get(org_id, source)
        if row is None or row.account != account:
            if row is None or row.state != STOPPED:
                await self.start(org_id, source, account)
            return
        if row.state == RUNNING:
            await self._queue_step(row)
            return
        rested = utc_now() - as_utc(row.updated_at) >= LOOK_AGAIN
        again = row.state in (ERROR, FULL) or (row.state == DONE and source in LOOKED_AT_AGAIN)
        if rested and again:
            await self._resume(row)

    async def _resume(self, row: MemoryImport) -> None:
        if await self._change(row, state=RUNNING, step=row.step + 1, error=None):
            row.step += 1
            await self._queue_step(row)

    async def _change(self, row: MemoryImport, **values: Any) -> bool:
        """Only if nobody changed it meanwhile (a Forget during a step wins)."""
        async with self._sessions() as db:
            result = await db.execute(
                update(MemoryImport)
                .where(
                    MemoryImport.id == row.id,
                    MemoryImport.step == row.step,
                    MemoryImport.state == row.state,
                )
                .values(updated_at=utc_now(), **values)
            )
            await db.commit()
            return result.rowcount == 1  # type: ignore[attr-defined]

    async def finish_step(self, row: MemoryImport, step: Step) -> None:
        reached = min(
            (as_utc(d) for d in (row.reached, step.reached) if d is not None), default=None
        )
        saved = await self._change(
            row,
            state=DONE if step.done else RUNNING,
            step=row.step + 1,
            cursor=json.dumps(step.cursor),
            imported=row.imported + step.imported,
            reached=reached,
            error=None,
        )
        if saved and not step.done:
            row.step += 1
            await self._queue_step(row)

    async def pause(self, row: MemoryImport, state: str, error: str | None = None) -> None:
        await self._change(row, state=state, error=error[:500] if error else None)

    async def stop_all(self, org_id: uuid.UUID) -> None:
        """After the owner forgets the memory: nothing comes back by itself."""
        async with self._sessions() as db:
            existing = {
                r.source
                for r in await db.scalars(
                    select(MemoryImport).where(MemoryImport.organization_id == org_id)
                )
            }
            for source in (EMAIL, SLACK, RECORDS):
                if source not in existing:
                    db.add(MemoryImport(organization_id=org_id, source=source, state=STOPPED))
            await db.execute(
                update(MemoryImport)
                .where(MemoryImport.organization_id == org_id)
                .values(state=STOPPED, cursor="{}", imported=0, reached=None, error=None)
            )
            await db.commit()


class MemoryImportJob:
    """The `memory_import` job: one step of one source."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        states: ImportStates,
        importers: dict[str, Importer],
        *,
        max_mb: int,
    ) -> None:
        self._sessions = sessions
        self._states = states
        self._importers = importers
        self._max_mb = max_mb

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("Job has no organisation", retryable=False)
        source = str(job.payload["source"])
        row = await self._states.get(job.organization_id, source)
        if row is None or row.state != RUNNING:
            return
        async with self._sessions() as db:
            size = await MailStore(db).size_mb()
        if size >= self._max_mb:
            # Live mail and chats are still kept; only the past waits.
            logger.warning("company memory is at its size limit", extra={"mb": round(size)})
            await self._states.pause(row, FULL)
            return
        place = Place(row.organization_id, row.account, json.loads(row.cursor or "{}"))
        try:
            step = await self._importers[source](place)
        except JobError as exc:
            if not exc.retryable:
                # Shown on the Integrations page; tried again after a day or a reconnect.
                await self._states.pause(row, ERROR, exc.message)
                return
            raise
        await self._states.finish_step(row, step)


class MemoryPoller:
    """Keeps every organisation's imports going, and queues vectors for pieces that
    have none (a Voyage key added later, or a busy moment)."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        queue: JobQueue,
        *,
        embeds: bool,
        minutes: int = 5,
    ) -> None:
        self._sessions = sessions
        self._queue = queue
        self._states = ImportStates(sessions, queue)
        self._embeds = embeds
        self._interval = minutes * 60

    async def run_once(self) -> None:
        async with self._sessions() as db:
            connections = (
                await db.execute(
                    select(
                        ChannelConnection.organization_id,
                        ChannelConnection.channel,
                        ChannelConnection.external_account,
                    ).where(ChannelConnection.channel.in_([Channel.GMAIL, Channel.SLACK]))
                )
            ).all()
            with_records = list(
                await db.scalars(
                    select(Organization.id).where(
                        Organization.spreadsheet_id.is_not(None),
                        Organization.drive_folder_id.is_not(None),
                    )
                )
            )
            waiting = (
                list(
                    await db.scalars(
                        select(MailChunk.organization_id)
                        .where(MailChunk.embedded.is_(False))
                        .distinct()
                    )
                )
                if self._embeds
                else []
            )
        for org_id, channel, account in connections:
            source = EMAIL if channel == Channel.GMAIL else SLACK
            await self._states.ensure(org_id, source, account)
        for org_id in with_records:
            await self._states.ensure(org_id, RECORDS)
        for org_id in waiting:
            await queue_embedding(self._queue, org_id)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("memory poll failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self._interval)


async def queue_embedding(queue: JobQueue, organization_id: uuid.UUID) -> None:
    await queue.enqueue(
        EMBED_MEMORY,
        {},
        organization_id=organization_id,
        dedupe_key=f"{EMBED_MEMORY}:{organization_id}",
        max_attempts=5,
    )
