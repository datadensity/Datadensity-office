"""Searching the company memory for the copilot (D-056, D-058).

    question ─► the copilot's reading: words to look for, amounts, kind, sender, dates
        amounts or kind given ─► mail_facts: exact filter ("invoices over 2.5 lakh")
        otherwise ─► pieces by words + pieces by meaning ─► merged (rank fusion)
        only a period, person or place ─► the newest items there
        nothing found ─► live Gmail search by words (mail not imported, not stored)

The model never sees the database; it gets the matching items' text to phrase
an answer, and the person gets links to the originals.
"""

import logging
import uuid
from dataclasses import replace

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Channel, MailFact, MailMessage
from app.integrations.gmail import GmailClient
from app.mail_memory.query import KINDS, MailFound, MailHit, MailQuery
from app.mail_memory.text import Embedder, EmbedError, fuse, snippet, terms, without_head
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.mail_memory.store import MailFilters, MailStore

logger = logging.getLogger(__name__)

MAX_HITS = 20
CANDIDATES = 60  # pieces from each search before merging
LIVE_RESULTS = 10
EXCERPTS = 8  # hits whose longer text the answer is phrased from
EXCERPT_CHARS = 1200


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
        filters = MailFilters(q.date_from, q.date_to, q.sender.strip(), q.source)
        async with self._sessions() as db:
            store = MailStore(db)
            if q.structured:
                found = await self._facts(store, org_id, q, filters)
                if found.hits or not q.text.strip():
                    return found
                # E.g. an old scan whose amount isn't known: at least find it by words.
                loose = await self._pieces(store, org_id, q, filters)
                note = "Nothing with that amount or kind is known, so these match by words."
                return replace(loose, notes=[note, *loose.notes]) if loose.hits else found
            else:
                found = await self._pieces(store, org_id, q, filters)
                if not found.hits and q.sender.strip():
                    # Not from them: perhaps about them (an uploaded Airtel bill).
                    about = replace(q, text=f"{q.sender} {q.text}", sender="")
                    found = await self._pieces(store, org_id, about, replace(filters, sender=""))
        if found.hits or q.source not in ("", "email"):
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
        notes = ["Amounts are as the document reader read them from each document."]
        if any(f.estimated for f in rows):
            notes.append(
                "For past and sent emails they were taken from the text by rules, without AI: "
                "open the original to be sure."
            )
        items = await store.known(org_id, [f.gmail_id for f in rows])
        hits = [_fact_hit(f, items.get(f.gmail_id)) for f in rows]
        return MailFound(hits, count, "facts" if hits else "none", notes)

    async def _pieces(
        self, store: MailStore, org_id: uuid.UUID, q: MailQuery, filters: MailFilters
    ) -> MailFound:
        words = terms(q.text)
        notes: list[str] = []
        if not words:
            if not (q.sender or q.source or q.date_from or q.date_to):
                return MailFound([], 0, "none", ["Say what to look for."])
            rankings = [await store.recent(org_id, filters, CANDIDATES)]
            notes.append("The newest first.")
        else:
            rankings = [await store.by_words(org_id, words, filters, CANDIDATES)]
        if words and self._embedder is not None:
            try:
                (vector,) = await self._embedder.embed([q.text], "query")
                rankings.append(await store.by_meaning(org_id, vector, filters, CANDIDATES))
            except EmbedError as exc:
                notes.append(f"Searched by words only: {exc}")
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
                snippet=snippet(without_head(piece.text), words),
                found_in=piece.source,
                source=message.source,
                place=message.place,
                link=message.link,
                excerpt=(snippet(piece.text, words, EXCERPT_CHARS) if len(best) < EXCERPTS else ""),
            )
        hits = list(best.values())
        return MailFound(hits[:MAX_HITS], len(hits), "memory" if hits else "none", notes)

    async def _live(self, org_id: uuid.UUID, q: MailQuery) -> MailFound | None:
        """Gmail's own search by words, for mail the import hasn't reached (or won't).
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
            ["Not in the company memory, so these come from Gmail's own search by words."],
        )


def _fact_hit(f: MailFact, item: MailMessage | None) -> MailHit:
    return MailHit(
        gmail_id=f.gmail_id,
        thread_id=f.thread_id,
        mailbox=item.mailbox if item else "",
        sender=(item.sender_name if item else "") or f.sender,
        subject=f.subject,
        received_at=f.received_at,
        snippet=f.summary,
        found_in=f.file_name,
        kind=f.kind,
        counterparty=f.counterparty,
        number=f.number,
        amount=f.amount,
        currency=f.currency,
        source=item.source if item else "email",
        place=item.place if item else "",
        link=item.link if item else "",
    )
