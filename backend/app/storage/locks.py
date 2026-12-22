"""Per-organisation write locks (plan §3.6 "serialized writes per organization").

Google Sheets has no transactions, so LedgerPilot lets only one writer at a time
touch an organisation's spreadsheet. Reads never take the lock.

- `PostgresAdvisoryLock`: across all API and worker processes (production).
- `LocalWriteLock`: within one process (SQLite / local development, tests).

Both are re-entrant within one task: a service can hold the lock across several
repository writes (e.g. invoice lines + header) and the repositories' own
`async with lock(org)` simply passes through. Ownership is tracked in a
ContextVar keyed by task, so only the task that took the lock re-enters it.
"""

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import ConflictError

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 30.0


class LockTimeout(ConflictError):
    code = "organization_busy"


class WriteLock(Protocol):
    def __call__(
        self, organization_id: uuid.UUID
    ) -> contextlib.AbstractAsyncContextManager[None]: ...


# (organisation, owning task) pairs held in this context. The task is part of the
# key because child tasks inherit a copy of the context: they must still wait.
_held: ContextVar[frozenset[tuple[uuid.UUID, int]]] = ContextVar(
    "held_write_locks", default=frozenset()
)


@contextlib.asynccontextmanager
async def _reentrant(
    organization_id: uuid.UUID, acquire: contextlib.AbstractAsyncContextManager[None]
) -> AsyncIterator[None]:
    key = (organization_id, id(asyncio.current_task()))
    held = _held.get()
    if key in held:
        yield
        return
    async with acquire:
        token = _held.set(held | {key})
        try:
            yield
        finally:
            _held.reset(token)


class LocalWriteLock:
    def __init__(self, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._locks: dict[uuid.UUID, asyncio.Lock] = {}
        self._timeout = timeout

    def __call__(self, organization_id: uuid.UUID) -> contextlib.AbstractAsyncContextManager[None]:
        return _reentrant(organization_id, self._acquire(organization_id))

    @contextlib.asynccontextmanager
    async def _acquire(self, organization_id: uuid.UUID) -> AsyncIterator[None]:
        lock = self._locks.setdefault(organization_id, asyncio.Lock())
        try:
            await asyncio.wait_for(lock.acquire(), self._timeout)
        except TimeoutError as exc:
            raise LockTimeout("Another change is in progress. Try again shortly.") from exc
        try:
            yield
        finally:
            lock.release()


def advisory_key(organization_id: uuid.UUID) -> int:
    """Signed 64-bit key for pg_advisory_lock."""
    return int.from_bytes(organization_id.bytes[:8], "big", signed=True)


class PostgresAdvisoryLock:
    POLL_SECONDS = 0.1

    def __init__(self, engine: AsyncEngine, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._engine = engine
        self._timeout = timeout

    def __call__(self, organization_id: uuid.UUID) -> contextlib.AbstractAsyncContextManager[None]:
        return _reentrant(organization_id, self._acquire(organization_id))

    @contextlib.asynccontextmanager
    async def _acquire(self, organization_id: uuid.UUID) -> AsyncIterator[None]:
        key = advisory_key(organization_id)
        async with self._engine.connect() as conn:
            deadline = time.monotonic() + self._timeout
            while not (
                await conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key})
            ).scalar():
                if time.monotonic() > deadline:
                    raise LockTimeout("Another change is in progress. Try again shortly.")
                await asyncio.sleep(self.POLL_SECONDS)
            try:
                yield
            finally:
                try:
                    await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                    await conn.commit()
                except Exception:
                    # Session locks outlive transactions: never return this
                    # connection to the pool still holding the lock.
                    logger.exception("advisory unlock failed; discarding connection")
                    await conn.invalidate()


def create_write_lock(engine: AsyncEngine) -> WriteLock:
    if engine.dialect.name == "postgresql":
        return PostgresAdvisoryLock(engine)
    return LocalWriteLock()
