"""The mail memory's tables (D-056): store emails and their pieces, and find them.

Two search paths, chosen by what the database has:
- Postgres: full-text search with the GIN index, and pgvector's nearest
  neighbours when migration 0013 could add the `embedding` column.
- Otherwise (SQLite, or Postgres without pgvector): words matched with LIKE,
  and vectors kept as JSON and compared in Python over the newest pieces.
"""

import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import Select, delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MailChunk, MailFact, MailMessage
from app.mail_memory.text import chunks, close_enough, cosine, keyword_score, tsquery

logger = logging.getLogger(__name__)

# Pieces compared in Python when the database can't search vectors itself.
PYTHON_VECTOR_WINDOW = 5000

_vector_column: dict[str, bool] = {}  # per database URL: does mail_chunks.embedding exist?


@dataclass(frozen=True)
class MailFilters:
    date_from: date | None = None
    date_to: date | None = None
    sender: str = ""  # part of the address or name

    def apply(self, query: Select, received: object, *who: object) -> Select:
        if self.date_from:
            query = query.where(received >= datetime.combine(self.date_from, time.min, UTC))
        if self.date_to:
            query = query.where(received <= datetime.combine(self.date_to, time.max, UTC))
        if self.sender:
            like = f"%{self.sender.lower()}%"
            query = query.where(or_(*(func.lower(w).like(like) for w in who)))
        return query


@dataclass(frozen=True)
class NewMail:
    mailbox: str
    gmail_id: str
    thread_id: str
    sender: str
    sender_name: str
    subject: str
    received_at: datetime
    attachment_names: list[str]
    pieces: list[tuple[str, str]]  # (source, text): "email" or an attachment's name


@dataclass(frozen=True)
class NewFact:
    gmail_id: str
    thread_id: str
    document_id: uuid.UUID
    file_name: str
    kind: str
    counterparty: str
    number: str
    issue_date: date | None
    amount: Decimal | None
    currency: str
    summary: str
    subject: str
    sender: str
    received_at: datetime


@dataclass(frozen=True)
class MemoryStats:
    messages: int
    pieces: int
    with_meaning: int
    facts: int
    since: datetime | None


class MailStore:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @property
    def _postgres(self) -> bool:
        return self.db.get_bind().dialect.name == "postgresql"

    async def vectors_in_db(self) -> bool:
        """pgvector's column exists (checked once per database)."""
        if not self._postgres:
            return False
        url = str(self.db.get_bind().url)
        if url not in _vector_column:
            found = await self.db.scalar(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = 'mail_chunks' AND column_name = 'embedding'"
                )
            )
            _vector_column[url] = found is not None
        return _vector_column[url]

    # --- Writing ----------------------------------------------------------------------

    async def has(self, org_id: uuid.UUID, gmail_id: str) -> MailMessage | None:
        return await self.db.scalar(
            select(MailMessage).where(
                MailMessage.organization_id == org_id, MailMessage.gmail_id == gmail_id
            )
        )

    async def add(self, org_id: uuid.UUID, mail: NewMail) -> MailMessage | None:
        """Store the email and its pieces; None if it was already stored."""
        row = MailMessage(
            organization_id=org_id,
            mailbox=mail.mailbox,
            gmail_id=mail.gmail_id,
            thread_id=mail.thread_id,
            sender=mail.sender[:320],
            sender_name=mail.sender_name[:255],
            subject=mail.subject[:500],
            received_at=mail.received_at,
            attachment_names="\n".join(mail.attachment_names),
        )
        self.db.add(row)
        try:
            await self.db.flush()
        except IntegrityError:
            await self.db.rollback()
            return None
        position = 0
        for source, body in mail.pieces:
            for piece in chunks(body):
                self.db.add(
                    MailChunk(
                        organization_id=org_id,
                        message_id=row.id,
                        position=position,
                        source=source[:255],
                        text=piece,
                    )
                )
                position += 1
        await self.db.commit()
        return row

    async def add_piece(self, org_id: uuid.UUID, gmail_id: str, source: str, body: str) -> bool:
        """Add text to a stored email (what the reader found in an attachment)."""
        message = await self.has(org_id, gmail_id)
        if message is None:
            return False
        last = await self.db.scalar(
            select(func.max(MailChunk.position)).where(MailChunk.message_id == message.id)
        )
        position = (last if last is not None else -1) + 1
        for piece in chunks(body):
            self.db.add(
                MailChunk(
                    organization_id=org_id,
                    message_id=message.id,
                    position=position,
                    source=source[:255],
                    text=piece,
                )
            )
            position += 1
        await self.db.commit()
        return True

    async def unembedded(self, org_id: uuid.UUID, limit: int) -> list[MailChunk]:
        rows = await self.db.scalars(
            select(MailChunk)
            .where(MailChunk.organization_id == org_id, MailChunk.embedded.is_(False))
            .order_by(MailChunk.created_at.desc())
            .limit(limit)
        )
        return list(rows)

    async def save_vectors(self, pieces: Sequence[MailChunk], vectors: list[list[float]]) -> None:
        in_db = await self.vectors_in_db()
        for piece, vector in zip(pieces, vectors, strict=True):
            if in_db:
                await self.db.execute(
                    text("UPDATE mail_chunks SET embedding = CAST(:v AS vector) WHERE id = :id"),
                    {"v": _vector_literal(vector), "id": piece.id},
                )
                await self.db.execute(
                    update(MailChunk).where(MailChunk.id == piece.id).values(embedded=True)
                )
            else:
                await self.db.execute(
                    update(MailChunk)
                    .where(MailChunk.id == piece.id)
                    .values(embedded=True, embedding_json=json.dumps(vector))
                )
        await self.db.commit()

    async def add_fact(self, org_id: uuid.UUID, fact: NewFact) -> None:
        existing = await self.db.scalar(
            select(MailFact).where(
                MailFact.organization_id == org_id, MailFact.document_id == fact.document_id
            )
        )
        values = {k: v for k, v in fact.__dict__.items()}
        values["counterparty"] = fact.counterparty[:500]
        values["number"] = fact.number[:255]
        values["currency"] = fact.currency[:8]
        values["subject"] = fact.subject[:500]
        values["file_name"] = fact.file_name[:255]
        if existing is None:
            self.db.add(MailFact(organization_id=org_id, **values))
        else:
            for key, value in values.items():
                setattr(existing, key, value)
        try:
            await self.db.commit()
        except IntegrityError:  # recorded at the same moment by a retried job
            await self.db.rollback()

    async def forget(self, org_id: uuid.UUID) -> None:
        await self.db.execute(delete(MailFact).where(MailFact.organization_id == org_id))
        await self.db.execute(delete(MailChunk).where(MailChunk.organization_id == org_id))
        await self.db.execute(delete(MailMessage).where(MailMessage.organization_id == org_id))
        await self.db.commit()

    async def stats(self, org_id: uuid.UUID) -> MemoryStats:
        messages, since = (
            await self.db.execute(
                select(func.count(MailMessage.id), func.min(MailMessage.received_at)).where(
                    MailMessage.organization_id == org_id
                )
            )
        ).one()
        pieces, with_meaning = (
            await self.db.execute(
                select(
                    func.count(MailChunk.id),
                    func.count(MailChunk.id).filter(MailChunk.embedded.is_(True)),
                ).where(MailChunk.organization_id == org_id)
            )
        ).one()
        facts = await self.db.scalar(
            select(func.count(MailFact.id)).where(MailFact.organization_id == org_id)
        )
        return MemoryStats(messages, pieces, with_meaning, facts or 0, since)

    # --- Reading ----------------------------------------------------------------------

    def _pieces(self, org_id: uuid.UUID, filters: MailFilters) -> Select:
        query = (
            select(MailChunk.id)
            .join(MailMessage, MailMessage.id == MailChunk.message_id)
            .where(MailChunk.organization_id == org_id)
        )
        return filters.apply(
            query, MailMessage.received_at, MailMessage.sender, MailMessage.sender_name
        )

    async def by_words(
        self, org_id: uuid.UUID, words: Sequence[str], filters: MailFilters, limit: int
    ) -> list[uuid.UUID]:
        """Pieces containing any of the words, best first."""
        if not words:
            return []
        if self._postgres:
            vector = func.to_tsvector(text("'simple'"), MailChunk.text)
            query = func.to_tsquery(text("'simple'"), tsquery(words))
            stmt = (
                self._pieces(org_id, filters)
                .where(vector.op("@@")(query))
                .order_by(func.ts_rank(vector, query).desc(), MailMessage.received_at.desc())
                .limit(limit)
            )
            return list(await self.db.scalars(stmt))
        like = [func.lower(MailChunk.text).like(f"%{w}%") for w in words]
        stmt = (
            self._pieces(org_id, filters)
            .add_columns(MailChunk.text, MailMessage.received_at)
            .where(or_(*like))
            .order_by(MailMessage.received_at.desc())
            .limit(limit * 5)
        )
        rows = (await self.db.execute(stmt)).all()
        rows.sort(key=lambda r: keyword_score(r[1], words), reverse=True)  # stable: newest first
        return [r[0] for r in rows[:limit]]

    async def by_meaning(
        self, org_id: uuid.UUID, vector: list[float], filters: MailFilters, limit: int
    ) -> list[uuid.UUID]:
        """Pieces near in meaning, best first. Nearest isn't always near: pieces below
        MIN_SIMILARITY, or far behind the best one, are left out."""
        if await self.vectors_in_db():
            literal = _vector_literal(vector)
            similarity = text("1 - (mail_chunks.embedding <=> CAST(:q AS vector))").bindparams(
                q=literal
            )
            distance = text("mail_chunks.embedding <=> CAST(:q2 AS vector)").bindparams(q2=literal)
            stmt = (
                self._pieces(org_id, filters)
                .add_columns(similarity)
                .where(text("mail_chunks.embedding IS NOT NULL"))
                .order_by(distance)
                .limit(limit)
            )
            scored = [(r[0], float(r[1])) for r in (await self.db.execute(stmt)).all()]
        else:
            stmt = (
                self._pieces(org_id, filters)
                .add_columns(MailChunk.embedding_json)
                .where(MailChunk.embedding_json.is_not(None))
                .order_by(MailChunk.created_at.desc())
                .limit(PYTHON_VECTOR_WINDOW)
            )
            rows = (await self.db.execute(stmt)).all()
            scored = sorted(
                ((r[0], cosine(vector, json.loads(r[1]))) for r in rows),
                key=lambda pair: pair[1],
                reverse=True,
            )[:limit]
        return close_enough(scored)

    async def pieces(
        self, ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[MailChunk, MailMessage]]:
        if not ids:
            return {}
        rows = await self.db.execute(
            select(MailChunk, MailMessage)
            .join(MailMessage, MailMessage.id == MailChunk.message_id)
            .where(MailChunk.id.in_(list(ids)))
        )
        return {c.id: (c, m) for c, m in rows.all()}

    async def facts(
        self,
        org_id: uuid.UUID,
        *,
        kinds: Sequence[str],
        amount_min: Decimal | None,
        amount_max: Decimal | None,
        currency: str,
        filters: MailFilters,
        limit: int,
    ) -> tuple[list[MailFact], int]:
        query = select(MailFact).where(MailFact.organization_id == org_id)
        if kinds:
            query = query.where(MailFact.kind.in_(list(kinds)))
        if amount_min is not None:
            query = query.where(MailFact.amount >= amount_min)
        if amount_max is not None:
            query = query.where(MailFact.amount <= amount_max)
        if currency:
            query = query.where(func.upper(MailFact.currency) == currency.upper())
        query = filters.apply(query, MailFact.received_at, MailFact.sender, MailFact.counterparty)
        count = await self.db.scalar(select(func.count()).select_from(query.subquery()))
        rows = await self.db.scalars(
            query.order_by(MailFact.amount.desc().nulls_last(), MailFact.received_at.desc()).limit(
                limit
            )
        )
        return list(rows), count or 0


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"
