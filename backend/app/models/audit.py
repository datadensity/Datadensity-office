from typing import Any

from pydantic import Field

from app.models.base import BaseRecord


class AuditEvent(BaseRecord):
    """One row of the AuditLog tab: who changed what, when."""

    actor: str
    action: str  # create | update | delete
    entity: str
    entity_id: str
    entity_version: int
    changes: dict[str, Any] = Field(default_factory=dict)
