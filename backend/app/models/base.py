"""Domain model base classes.

Every business record carries the common fields defined in plan §3.3. Records are
identified by UUID only — never by storage position (e.g. a Sheets row number).
`version` supports optimistic concurrency: an update must name the version it
read, and storage rejects it if the record has changed since.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class BaseRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = 1
    status: str | None = None
    source: str | None = None
    external_id: str | None = None
