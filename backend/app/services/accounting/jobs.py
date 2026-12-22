"""Background syncing: the `accounting_sync` job and the poller that queues it.

A sync is queued shortly after an approval, when a person presses "Sync now"
or retries a record, and every `ACCOUNTING_POLL_MINUTES` for each organisation
that has syncing turned on (which also catches cancellations). One job per
organisation at a time (dedupe key); a run that has more work than it takes
queues its continuation.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.accounting.adapter import AccountingAdapter, AccountingError
from app.core.security import TokenCipher
from app.db.models import ConnectionStatus
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import JobError
from app.services.accounting.connections import AccountingConnections
from app.services.accounting.events import queue_sync
from app.services.accounting.sync import LedgerSync
from app.services.documents.processor import OrganizationHandle

logger = logging.getLogger(__name__)

CONTINUE_AFTER = timedelta(seconds=60)  # stay well inside the provider's rate limit

OpenOrganization = Callable[[uuid.UUID], AbstractAsyncContextManager[OrganizationHandle]]


class AccountingSyncJob:
    def __init__(
        self,
        open_organization: OpenOrganization,
        sessions: async_sessionmaker[AsyncSession],
        cipher: TokenCipher,
        adapter: AccountingAdapter,
        queue: JobQueue,
    ) -> None:
        self._open = open_organization
        self._sessions = sessions
        self._cipher = cipher
        self._adapter = adapter
        self._queue = queue

    async def __call__(self, job: ClaimedJob) -> None:
        org_id = job.organization_id
        if org_id is None:
            raise JobError("Job has no organisation", retryable=False)
        async with self._sessions() as db:
            conns = AccountingConnections(db, self._cipher, self._adapter)
            conn = await conns.get(org_id)
            if conn is None or conn.status != ConnectionStatus.ACTIVE:
                return  # disconnected, or waiting for a person to reconnect
            settings = conns.settings(conn)
            if not settings.enabled:
                return
            try:
                session = await conns.session(conn)
                async with self._open(org_id) as org:
                    report = await LedgerSync(org.ctx, self._adapter, session, settings).run()
            except AccountingError as exc:
                if exc.revoked:
                    await conns.mark(conn, exc.message, status=ConnectionStatus.ERROR)
                    raise JobError(exc.message, retryable=False) from exc
                await conns.mark(conn, exc.message)
                raise JobError(exc.message, retryable=exc.retryable) from exc

            problem = (
                f"{report.failed} record{'s' if report.failed != 1 else ''} could not be sent. "
                "See the sync log."
                if report.failed
                else None
            )
            await conns.mark(conn, problem, synced=True)
            logger.info(
                "accounting sync done",
                extra={"organization_id": str(org_id), "report": report.summary()},
            )
        if report.remaining:
            await queue_sync(self._queue, org_id, delay=CONTINUE_AFTER, continuation=True)


class AccountingPoller:
    """Queues a sync for every organisation with syncing on, every few minutes."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        cipher: TokenCipher,
        adapter: AccountingAdapter,
        queue: JobQueue,
        *,
        minutes: int,
    ) -> None:
        self._sessions = sessions
        self._cipher = cipher
        self._adapter = adapter
        self._queue = queue
        self._interval = minutes * 60

    async def run_once(self) -> int:
        async with self._sessions() as db:
            conns = AccountingConnections(db, self._cipher, self._adapter)
            orgs = [c.organization_id for c in await conns.active() if conns.settings(c).enabled]
        for org_id in orgs:
            await queue_sync(self._queue, org_id)
        return len(orgs)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("accounting poll failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self._interval)
