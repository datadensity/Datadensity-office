import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.db.models import FeedbackKind


class FeedbackIn(BaseModel):
    kind: FeedbackKind
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=4000)]
    # The app path the person was on. Query strings are dropped: they can carry ids or searches.
    page: str | None = Field(default=None, max_length=255)

    @field_validator("page")
    @classmethod
    def _path_only(cls, value: str | None) -> str | None:
        if not value:
            return None
        path = value.split("?", 1)[0].split("#", 1)[0]
        return path if path.startswith("/") else None


class FeedbackOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
