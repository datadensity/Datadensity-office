"""Storage abstraction.

Services depend on `Repository`, never on a concrete backend. Phase 3 adds a
Google Sheets implementation; a PostgreSQL implementation can replace it later
without touching the finance services (plan §11, "Important Google Sheets
limitation").

Contract every implementation must honour:
- Records are scoped by `organization_id`; reads never cross organizations.
- `create` rejects a duplicate `id` with `ConflictError`. Given an
  `idempotency_key` it has already seen, it returns the record created then.
- `update` takes the version the caller read and rejects stale writes with
  `ConflictError`; on success the stored version is incremented.
- `create_many` writes several new records of one organisation at once (child
  rows such as line items); `delete_many` removes records by id, ignoring
  unknown ids. Business records are archived or cancelled, not deleted; delete
  is for superseded child rows.
- `existing` returns the record an idempotency key already produced, so a
  service can check before writing anything else.
"""

import builtins
from collections.abc import Iterable, Sequence
from typing import Protocol
from uuid import UUID

from app.models.base import BaseRecord


class Repository[T: BaseRecord](Protocol):
    async def get(self, organization_id: UUID, record_id: UUID) -> T: ...

    async def list(self, organization_id: UUID) -> list[T]: ...

    async def create(self, record: T, *, idempotency_key: str | None = None) -> T: ...

    async def update(self, record: T, *, expected_version: int) -> T: ...

    async def create_many(self, records: Sequence[T]) -> builtins.list[T]: ...

    async def delete_many(self, organization_id: UUID, record_ids: Iterable[UUID]) -> None: ...

    async def existing(self, organization_id: UUID, idempotency_key: str) -> T | None: ...
