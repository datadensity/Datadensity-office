"""Request and response bodies for /copilot and its saved chats."""

import json
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.copilot.drafts import Draft, DraftKind
from app.copilot.queries import ColumnKind, QueryResult
from app.copilot.understanding import Intent, Topic, Turn
from app.db.models import CopilotChat, CopilotChatMessage
from app.services.copilot import CopilotReply

MAX_MESSAGE = 2000
MAX_HISTORY = 20


class CopilotIn(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=MAX_MESSAGE)]
    # The chat to continue; none starts a new one. The conversation so far is
    # then read from the chat, and `history` is used only without one (older clients).
    chat_id: UUID | None = None
    history: Annotated[list[Turn], Field(max_length=MAX_HISTORY)] = []


class TotalsOut(BaseModel):
    subtotal: str
    tax_total: str
    total: str


class NewContactOut(BaseModel):
    kind: str  # customers | vendors
    name: str


class DraftOut(BaseModel):
    kind: DraftKind
    title: str
    ready: bool
    values: dict[str, Any]  # the finance API request body
    currency: str | None
    totals: TotalsOut | None
    new_contact: NewContactOut | None
    target_id: UUID | None
    notes: list[str]
    problems: list[str]

    @classmethod
    def of(cls, d: Draft) -> "DraftOut":
        return cls.model_validate(d.data())


class ColumnOut(BaseModel):
    key: str
    label: str
    kind: ColumnKind


class RowOut(BaseModel):
    cells: dict[str, str]
    href: str | None


class FigureOut(BaseModel):
    label: str
    currency: str
    amount: str


class ResultOut(BaseModel):
    topic: Topic
    title: str
    columns: list[ColumnOut]
    rows: list[RowOut]
    count: int
    truncated: bool
    figures: list[FigureOut]
    period_from: date | None
    period_to: date | None
    notes: list[str]

    @classmethod
    def of(cls, r: QueryResult) -> "ResultOut":
        start, end = r.period or (None, None)
        return cls(
            topic=r.topic,
            title=r.title,
            columns=[ColumnOut(key=c.key, label=c.label, kind=c.kind) for c in r.columns],
            rows=[RowOut(cells=row.cells, href=row.href) for row in r.rows],
            count=r.count,
            truncated=r.truncated,
            figures=[
                FigureOut(label=f.label, currency=f.currency, amount=str(f.amount))
                for f in r.figures
            ],
            period_from=None if start == date.min else start,
            period_to=end,
            notes=r.notes,
        )


class CopilotOut(BaseModel):
    intent: Intent
    reply: str
    draft: DraftOut | None
    result: ResultOut | None
    # Where the reply was kept: its chat, and the reply's own id there.
    chat_id: UUID | None = None
    message_id: UUID | None = None

    @classmethod
    def of(cls, r: CopilotReply) -> "CopilotOut":
        return cls(
            intent=r.intent,
            reply=r.reply,
            draft=DraftOut.of(r.draft) if r.draft else None,
            result=ResultOut.of(r.result) if r.result else None,
        )


# --- Saved chats (D-057) --------------------------------------------------------------


class SubmitOut(BaseModel):
    entity: Literal["invoice", "expense"]
    id: UUID
    version: int


class SavedDraft(BaseModel):
    """What a reply's draft became: a link to the record, and whether it was
    then submitted for approval."""

    href: Annotated[str, Field(max_length=500)]
    label: Annotated[str, Field(max_length=100)]
    message: Annotated[str, Field(max_length=300)]
    submit: SubmitOut | None = None
    submitted: bool = False

    @field_validator("href")
    @classmethod
    def _inside_the_app(cls, value: str) -> str:
        if not value.startswith("/") or value.startswith("//"):
            raise ValueError("must be a path inside the app")
        return value


class ChatSummaryOut(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, c: CopilotChat) -> "ChatSummaryOut":
        return cls(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at)


class ChatMessageOut(BaseModel):
    id: UUID
    role: Literal["user", "assistant", "error"]
    text: str
    reply: CopilotOut | None  # assistant turns
    error_code: str | None  # error turns: why there was no reply
    saved: SavedDraft | None
    created_at: datetime

    @classmethod
    def of(cls, m: CopilotChatMessage) -> "ChatMessageOut":
        stored = json.loads(m.reply) if m.reply else None
        return cls(
            id=m.id,
            role=m.role,  # type: ignore[arg-type]
            text=m.text,
            reply=CopilotOut.model_validate(stored) if m.role == "assistant" and stored else None,
            error_code=(stored or {}).get("code") if m.role == "error" else None,
            saved=SavedDraft.model_validate_json(m.saved) if m.saved else None,
            created_at=m.created_at,
        )


class ChatOut(ChatSummaryOut):
    messages: list[ChatMessageOut]
    waiting: bool  # the last question is still being answered


class SavedIn(BaseModel):
    saved: SavedDraft
