"""Searching the mail memory for the copilot (D-056).

    question ─► the copilot's reading: words to look for, amounts, kind, sender, dates
        amounts or kind given ─► mail_facts: exact filter ("invoices over 2.5 lakh")
        otherwise ─► pieces by words + pieces by meaning ─► merged (rank fusion)
        nothing found ─► live Gmail search by words (older mail, not stored)

The model never sees the database; it gets the matching emails' snippets to
phrase an answer, and the person gets links to the emails themselves.
"""

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Channel, MailFact
from app.integrations.gmail import GmailClient
from app.mail_memory.query import KINDS, MailFound, MailHit, MailQuery
from app.mail_memory.text import Embedder, EmbedError, fuse, snippet, terms
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.mail_memory.store import MailFilters, MailStore

logger = logging.getLogger(__name__)

MAX_HITS = 20
CANDIDATES = 60  # pieces from each search before merging
LIVE_RESULTS = 10


class MailSearch:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        gateway: ChannelGateway,
        embedder: Embedder | None,
    ) -> None:
        self._sessions = sessions
        self._gateway = gateway
        self._embedder = embedder

    @property
    def by_meaning(self) -> bool:
        return self._embedder is not None

    async def search(self, org_id: uuid.UUID, q: MailQuery) -> MailFound:
        filters = MailFilters(q.date_from, q.date_to, q.sender.strip())
        async with self._sessions() as db:
            store = MailStore(db)
            if q.structured:
                found = await self._facts(store, org_id, q, filters)
            else:
                found = await self._pieces(store, org_id, q, filters)
        if found.hits or q.structured:
            return found
        live = await self._live(org_id, q)
        return live or found

    async def _facts(
        self, store: MailStore, org_id: uuid.UUID, q: MailQuery, filters: MailFilters
    ) -> MailFound:
        rows, count = await store.facts(
            org_id,
            kinds=KINDS.get(q.kind, ()),
            amount_min=q.amount_min,
            amount_max=q.amount_max,
            currency=q.currency,
            filters=filters,
            limit=MAX_HITS,
        )
        notes = [
            "Amounts come from the documents attached to emails (or invoices written in the "
            "email), as the document reader read them."
        ]
        mailboxes = {m.gmail_id: m.mailbox for m in await self._messages(store, org_id, rows)}
        hits = [_fact_hit(f, mailboxes.get(f.gmail_id, "")) for f in rows]
        return MailFound(hits, count, "facts" if hits else "none", notes)

    async def _messages(self, store: MailStore, org_id: uuid.UUID, rows: list[MailFact]):
        found = []
        for gmail_id in {f.gmail_id for f in rows}:
            if (m := await store.has(org_id, gmail_id)) is not None:
                found.append(m)
        return found

    async def _pieces(
        self, store: MailStore, org_id: uuid.UUID, q: MailQuery, filters: MailFilters
    ) -> MailFound:
        words = terms(q.text)
        rankings = [await store.by_words(org_id, words, filters, CANDIDATES)]
        notes: list[str] = []
        if self._embedder is not None and q.text.strip():
            try:
                (vector,) = await self._embedder.embed([q.text], "query")
                rankings.append(await store.by_meaning(org_id, vector, filters, CANDIDATES))
            except EmbedError as exc:
                notes.append(f"Searched by words only: {exc}")
        elif not words:
            return MailFound([], 0, "none", ["Say what to look for in the emails."])
        found = await store.pieces(fuse(rankings))
        best: dict[uuid.UUID, MailHit] = {}  # one row per email, its best piece
        for piece_id in fuse(rankings):
            if piece_id not in found:
                continue
            piece, message = found[piece_id]
            if message.id in best:
                continue
            best[message.id] = MailHit(
                gmail_id=message.gmail_id,
                thread_id=message.thread_id,
                mailbox=message.mailbox,
                sender=message.sender_name or message.sender,
                subject=message.subject,
                received_at=message.received_at,
                snippet=snippet(piece.text, words),
                found_in=piece.source,
            )
        hits = list(best.values())
        return MailFound(hits[:MAX_HITS], len(hits), "memory" if hits else "none", notes)

    async def _live(self, org_id: uuid.UUID, q: MailQuery) -> MailFound | None:
        """Gmail's own search by words, for mail from before the memory started.
        Only the list of matches is read; nothing is stored."""
        words = terms(q.text)
        if not words:
            return None
        async with self._gateway.directory() as d:
            conn = await d.connection(org_id, Channel.GMAIL)
            if conn is None or conn.connected_by_user_id is None:
                return None
            owner, mailbox = conn.connected_by_user_id, conn.external_account
        gmail = GmailClient(self._gateway.clients.workspace.api(owner))
        query = " OR ".join(words[:8])
        if q.sender:
            query = f"({query}) from:{q.sender.split()[0]}"
        if q.date_from:
            query += f" after:{q.date_from:%Y/%m/%d}"
        if q.date_to:
            query += f" before:{q.date_to:%Y/%m/%d}"
        try:
            with channel_errors():
                ids = await gmail.search(query, limit=LIVE_RESULTS)
                heads = [await gmail.headers(i) for i in ids]
        except ChannelFailure as exc:
            logger.warning("live gmail search failed", extra={"error": exc.message})
            return None
        hits = [
            MailHit(
                gmail_id=h.id,
                thread_id=h.thread_id,
                mailbox=mailbox,
                sender=h.from_name or h.from_address,
                subject=h.subject,
                received_at=h.received_at,
                snippet=h.snippet,
                found_in="Gmail search",
            )
            for h in heads
        ]
        if not hits:
            return None
        return MailFound(
            hits,
            len(hits),
            "gmail",
            [
                "Not in the mail memory, so these come from Gmail's own search by words "
                "(the memory holds mail from the day Gmail was connected)."
            ],
        )


def _fact_hit(f: MailFact, mailbox: str) -> MailHit:
    return MailHit(
        gmail_id=f.gmail_id,
        thread_id=f.thread_id,
        mailbox=mailbox,
        sender=f.sender,
        subject=f.subject,
        received_at=f.received_at,
        snippet=f.summary,
        found_in=f.file_name,
        kind=f.kind,
        counterparty=f.counterparty,
        number=f.number,
        amount=f.amount,
        currency=f.currency,
    )
