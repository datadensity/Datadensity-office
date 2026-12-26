"""The company memory's tables (D-056, D-058): store emails, chat messages and
documents with their pieces, and find them.

Two search paths, chosen by what the database has:
- Postgres: full-text search with the GIN index, and pgvector's nearest
  neighbours when migration 0013 could add the `embedding` column.
- Otherwise (SQLite, or Postgres without pgvector): words matched with LIKE,
  and vectors kept as JSON and compared in Python over the newest pieces.
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    Float,
    Select,
    cast,
    delete,
    func,
    literal,
    or_,
    select,
    text,
    union_all,
    update,
)
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import as_utc
from app.db.models import MailChunk, MailFact, MailMessage
from app.mail_memory.text import chunks, close_enough, cosine, keyword_score, tsquery

logger = logging.getLogger(__name__)

# Pieces compared in Python when the database can't search vectors itself.
PYTHON_VECTOR_WINDOW = 5000

KEY_LENGTH = 64  # mail_messages.gmail_id
# Text, vector and indexes; measured at 7,100 for short pieces on Postgres, so on the
# high side: the estimate must not let the memory outgrow its limit.
BYTES_PER_PIECE = 9_000


def item_key(raw: str) -> str:
    """A key that fits its column: long channel ids (WhatsApp's) are hashed, keeping
    the "whatsapp:" in front."""
    if len(raw) <= KEY_LENGTH:
        return raw
    prefix, _, rest = raw.partition(":")
    return f"{prefix}:{hashlib.sha256(rest.encode()).hexdigest()[:40]}"


_vector_column: dict[str, bool] = {}  # per database URL: does mail_chunks.embedding exist?


@dataclass(frozen=True)
class MailFilters:
    date_from: date | None = None
    date_to: date | None = None
    sender: str = ""  # part of the address or name (or of the channel or chat)
    source: str = ""  # email | slack | whatsapp | document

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
    source: str = "email"
    place: str = ""  # the Slack channel or WhatsApp chat
    link: str = ""  # opens the original, when it has an address of its own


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
    estimated: bool = False


@dataclass(frozen=True)
class MemoryStats:
    messages: int
    by_source: dict[str, int]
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

    async def known(self, org_id: uuid.UUID, keys: Sequence[str]) -> dict[str, MailMessage]:
        """The items already stored, by key."""
        if not keys:
            return {}
        rows = await self.db.scalars(
            select(MailMessage).where(
                MailMessage.organization_id == org_id, MailMessage.gmail_id.in_(list(keys))
            )
        )
        return {m.gmail_id: m for m in rows}

    @staticmethod
    def _row(org_id: uuid.UUID, mail: NewMail) -> MailMessage:
        return MailMessage(
            id=uuid.uuid4(),
            organization_id=org_id,
            mailbox=mail.mailbox,
            gmail_id=mail.gmail_id,
            thread_id=mail.thread_id,
            sender=mail.sender[:320],
            sender_name=mail.sender_name[:255],
            subject=mail.subject[:500],
            received_at=mail.received_at,
            attachment_names="\n".join(mail.attachment_names),
            source=mail.source,
            place=mail.place[:255],
            link=mail.link[:500],
        )

    def _add_pieces(self, org_id: uuid.UUID, row: MailMessage, mail: NewMail) -> None:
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

    async def replace_all(self, org_id: uuid.UUID, items: Sequence[NewMail]) -> None:
        """Store many items at once, replacing the ones with the same keys (an
        imported chat, imported again with newer messages)."""
        keys = [i.gmail_id for i in items]
        for start in range(0, len(keys), 500):
            old = select(MailMessage.id).where(
                MailMessage.organization_id == org_id,
                MailMessage.gmail_id.in_(keys[start : start + 500]),
            )
            await self.db.execute(delete(MailChunk).where(MailChunk.message_id.in_(old)))
            await self.db.execute(delete(MailMessage).where(MailMessage.id.in_(old)))
        rows = [self._row(org_id, i) for i in items]
        self.db.add_all(rows)
        await self.db.flush()
        for row, item in zip(rows, items, strict=True):
            self._add_pieces(org_id, row, item)
        await self.db.commit()

    async def add(self, org_id: uuid.UUID, mail: NewMail) -> MailMessage | None:
        """Store the item and its pieces; None if it was already stored."""
        row = self._row(org_id, mail)
        self.db.add(row)
        try:
            await self.db.flush()
        except IntegrityError:
            await self.db.rollback()
            return None
        self._add_pieces(org_id, row, mail)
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
        if not fact.estimated:  # what the reader read replaces what rules guessed
            await self.db.execute(
                delete(MailFact).where(
                    MailFact.organization_id == org_id,
                    MailFact.gmail_id == fact.gmail_id,
                    MailFact.estimated.is_(True),
                )
            )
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
        values["sender"] = fact.sender[:320]
        if existing is None:
            self.db.add(MailFact(organization_id=org_id, **values))
        else:
            for key, value in values.items():
                setattr(existing, key, value)
        try:
            await self.db.commit()
        except IntegrityError:  # recorded at the same moment by a retried job
            await self.db.rollback()

    async def documents_known(self, org_id: uuid.UUID) -> set[uuid.UUID]:
        """Documents whose facts are stored."""
        return set(
            await self.db.scalars(
                select(MailFact.document_id).where(MailFact.organization_id == org_id)
            )
        )

    async def forget(self, org_id: uuid.UUID) -> None:
        await self.db.execute(delete(MailFact).where(MailFact.organization_id == org_id))
        await self.db.execute(delete(MailChunk).where(MailChunk.organization_id == org_id))
        await self.db.execute(delete(MailMessage).where(MailMessage.organization_id == org_id))
        await self.db.commit()

    async def stats(self, org_id: uuid.UUID) -> MemoryStats:
        rows = (
            await self.db.execute(
                select(
                    MailMessage.source,
                    func.count(MailMessage.id),
                    func.min(MailMessage.received_at),
                )
                .where(MailMessage.organization_id == org_id)
                .group_by(MailMessage.source)
            )
        ).all()
        by_source = {r[0]: r[1] for r in rows}
        since = min((as_utc(r[2]) for r in rows), default=None)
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
        return MemoryStats(
            sum(by_source.values()), by_source, pieces, with_meaning, facts or 0, since
        )

    async def size_mb(self) -> float:
        """Database space the memory uses, for every organisation together. Postgres
        keeps the room of deleted rows and fills it again, so after a Forget the
        tables stay big while the memory is nearly empty: the smaller number counts."""
        size = (await self.db.scalar(select(func.count(MailChunk.id))) or 0) * BYTES_PER_PIECE
        if self._postgres:
            on_disk = await self.db.scalar(
                text(
                    "SELECT pg_total_relation_size('mail_chunks') "
                    "+ pg_total_relation_size('mail_messages')"
                )
            )
            size = min(size, on_disk or 0)
        return float(size) / 1_000_000

    # --- Reading ----------------------------------------------------------------------

    def _pieces(self, org_id: uuid.UUID, filters: MailFilters) -> Select:
        query = (
            select(MailChunk.id)
            .join(MailMessage, MailMessage.id == MailChunk.message_id)
            .where(MailChunk.organization_id == org_id)
        )
        return self._filtered(query, filters)

    @staticmethod
    def _filtered(query: Select, filters: MailFilters) -> Select:
        if filters.source:
            query = query.where(MailMessage.source == filters.source)
        return filters.apply(
            query,
            MailMessage.received_at,
            MailMessage.sender,
            MailMessage.sender_name,
            MailMessage.place,
        )

    async def recent(self, org_id: uuid.UUID, filters: MailFilters, limit: int) -> list[uuid.UUID]:
        """The newest items' first pieces: "what came in on Slack last week"."""
        stmt = (
            self._pieces(org_id, filters)
            .where(MailChunk.position == 0)
            .order_by(MailMessage.received_at.desc())
            .limit(limit)
        )
        return list(await self.db.scalars(stmt))

    async def by_words(
        self, org_id: uuid.UUID, words: Sequence[str], filters: MailFilters, limit: int
    ) -> list[uuid.UUID]:
        """Pieces containing any of the words, best first."""
        if not words:
            return []
        if self._postgres:
            await self.db.execute(text("SET LOCAL enable_seqscan = off"))
            found = list(await self.db.scalars(self._ranked(org_id, words, filters, limit)))
            await self.db.execute(text("SET LOCAL enable_seqscan = on"))
            return found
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

    def _ranked(
        self, org_id: uuid.UUID, words: Sequence[str], filters: MailFilters, limit: int
    ) -> Select:
        """Each word is looked up in the index by itself; a piece scores the words it
        has, rare ones more ("Andheri" says more than "office"), newest first among
        equals. ts_rank would read every matching text again: seconds for a common
        word over years of records, and it doesn't know which words are rare.

        Postgres doesn't know what splitting a text into words costs, and would rather
        do that for all of the organisation's texts than use the words' index. So the
        words come first, by themselves, and `coalesce` keeps the organisation (still
        checked) from being the index it picks."""
        vector = func.to_tsvector(text("'simple'"), MailChunk.text)
        found = (
            union_all(
                *(
                    select(MailChunk.id, MailChunk.message_id, literal(n).label("word")).where(
                        vector.op("@@")(func.to_tsquery(text("'simple'"), tsquery([word]))),
                        func.coalesce(MailChunk.organization_id, MailChunk.message_id) == org_id,
                    )
                    for n, word in enumerate(words)
                )
            )
            .cte("found")
            .prefix_with("MATERIALIZED")
        )
        hits = self._filtered(
            select(found.c.id, found.c.word, MailMessage.received_at.label("at"))
            .join(MailMessage, MailMessage.id == found.c.message_id)
            .where(MailMessage.organization_id == org_id),
            filters,
        ).cte("hits")
        everything = select(func.count()).select_from(hits).scalar_subquery()
        weights = (
            select(hits.c.word, (1 + func.ln(everything / cast(func.count(), Float))).label("w"))
            .group_by(hits.c.word)
            .cte("weights")
        )
        return (
            select(hits.c.id)
            .join(weights, weights.c.word == hits.c.word)
            .group_by(hits.c.id, hits.c.at)
            .order_by(func.sum(weights.c.w).desc(), hits.c.at.desc())
            .limit(limit)
        )

    async def by_meaning(
        self, org_id: uuid.UUID, vector: list[float], filters: MailFilters, limit: int
    ) -> list[uuid.UUID]:
        """Pieces near in meaning, best first. Nearest isn't always near: pieces below
        MIN_SIMILARITY, or far behind the best one, are left out."""
        if await self.vectors_in_db():
            await self._search_deeper()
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

    async def _search_deeper(self) -> None:
        """A date, person or source filter is applied after the vector index has
        picked its nearest pieces, which over years of records can leave nothing.
        pgvector 0.8 can keep looking until enough match; older versions can't."""
        try:
            async with self.db.begin_nested():
                await self.db.execute(text("SET LOCAL hnsw.ef_search = 100"))
                await self.db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        except DBAPIError:
            logger.debug("pgvector has no iterative scan")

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
        if filters.source:
            query = query.where(
                MailFact.gmail_id.in_(
                    select(MailMessage.gmail_id).where(
                        MailMessage.organization_id == org_id,
                        MailMessage.source == filters.source,
                    )
                )
            )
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
