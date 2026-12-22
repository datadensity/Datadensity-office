"""In-memory repository.

Reference implementation of the `Repository` contract. Used by tests and local
development without Google credentials. Not for production: data is lost on
restart and is not shared between processes.
"""

import asyncio
import builtins
from collections.abc import Iterable, Sequence
from uuid import UUID

from app.core.errors import ConflictError, NotFoundError
from app.models.base import BaseRecord, utc_now


class InMemoryRepository[T: BaseRecord]:
    def __init__(self, entity_name: str) -> None:
        self._entity = entity_name
        self._records: dict[UUID, T] = {}
        self._idempotency: dict[tuple[UUID, str], UUID] = {}
        self._lock = asyncio.Lock()

    async def get(self, organization_id: UUID, record_id: UUID) -> T:
        record = self._records.get(record_id)
        if record is None or record.organization_id != organization_id:
            raise NotFoundError(f"{self._entity} not found", details={"id": str(record_id)})
        return record

    async def list(self, organization_id: UUID) -> list[T]:
        return [r for r in self._records.values() if r.organization_id == organization_id]

    async def create(self, record: T, *, idempotency_key: str | None = None) -> T:
        async with self._lock:
            if idempotency_key:
                seen = self._idempotency.get((record.organization_id, idempotency_key))
                if seen is not None:
                    return self._records[seen]
            if record.id in self._records:
                raise ConflictError(
                    f"{self._entity} already exists", details={"id": str(record.id)}
                )
            self._records[record.id] = record
            if idempotency_key:
                self._idempotency[(record.organization_id, idempotency_key)] = record.id
            return record

    async def create_many(self, records: Sequence[T]) -> builtins.list[T]:
        async with self._lock:
            clashes = [str(r.id) for r in records if r.id in self._records]
            if clashes:
                raise ConflictError(f"{self._entity} already exists", details={"ids": clashes})
            for r in records:
                self._records[r.id] = r
            return list(records)

    async def delete_many(self, organization_id: UUID, record_ids: Iterable[UUID]) -> None:
        async with self._lock:
            for rid in record_ids:
                record = self._records.get(rid)
                if record is not None and record.organization_id == organization_id:
                    del self._records[rid]

    async def existing(self, organization_id: UUID, idempotency_key: str) -> T | None:
        seen = self._idempotency.get((organization_id, idempotency_key))
        return None if seen is None else self._records.get(seen)

    async def update(self, record: T, *, expected_version: int) -> T:
        async with self._lock:
            current = await self.get(record.organization_id, record.id)
            if current.version != expected_version:
                raise ConflictError(
                    f"{self._entity} was modified by someone else",
                    details={
                        "expected_version": expected_version,
                        "actual_version": current.version,
                    },
                )
            updated = record.model_copy(
                update={
                    "version": current.version + 1,
                    "created_at": current.created_at,
                    "updated_at": utc_now(),
                }
            )
            self._records[record.id] = updated
            return updated
