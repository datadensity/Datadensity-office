"""Request and response bodies for /copilot."""

from datetime import date
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.copilot.drafts import Draft, DraftKind
from app.copilot.queries import ColumnKind, QueryResult
from app.copilot.understanding import Intent, Topic, Turn
from app.services.copilot import CopilotReply

MAX_MESSAGE = 2000
MAX_HISTORY = 20


class CopilotIn(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=MAX_MESSAGE)]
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

    @classmethod
    def of(cls, r: CopilotReply) -> "CopilotOut":
        return cls(
            intent=r.intent,
            reply=r.reply,
            draft=DraftOut.of(r.draft) if r.draft else None,
            result=ResultOut.of(r.result) if r.result else None,
        )
