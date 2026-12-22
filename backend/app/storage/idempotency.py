"""Idempotency keys (plan §3.6).

A caller that may retry a create (a webhook delivered twice, a double-clicked
button, a worker retry) passes the same key each time; the first create wins and
later ones return the same record. Keys live in the platform database, not the
spreadsheet, so a manual sheet edit can't break them.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import IdempotencyKey


class IdempotencyStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def lookup(self, organization_id: uuid.UUID, key: str) -> uuid.UUID | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(IdempotencyKey.record_id).where(
                    IdempotencyKey.organization_id == organization_id, IdempotencyKey.key == key
                )
            )

    async def save(
        self, organization_id: uuid.UUID, key: str, entity: str, record_id: uuid.UUID
    ) -> None:
        # Its own transaction: committed as soon as the sheet write succeeded,
        # independent of whatever request or job triggered it.
        async with self._sessions() as session:
            session.add(
                IdempotencyKey(
                    organization_id=organization_id, key=key, entity=entity, record_id=record_id
                )
            )
            await session.commit()
