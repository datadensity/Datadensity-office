"""Past email into the company memory (D-058): newest first, back to the limit.

Into the memory only. The Inbox and Documents take new mail alone (gmail_sync),
and nothing here is read by the AI: amounts of past invoices come from their text
(mail_memory/estimate.py).
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import as_utc, utc_now
from app.db.models import Channel
from app.integrations.gmail import GmailClient
from app.jobs.worker import JobError
from app.services.channels.gateway import ChannelFailure, ChannelGateway, channel_errors
from app.services.mail_memory.imports import Place, Step
from app.services.mail_memory.indexer import MailIndexer
from app.services.mail_memory.store import MailStore

logger = logging.getLogger(__name__)

BATCH = 25


def floor_of(years: int) -> datetime | None:
    """How far back imports go; None for everything there is."""
    return utc_now() - timedelta(days=round(365.25 * years)) if years else None


class MailHistory:
    def __init__(
        self,
        gateway: ChannelGateway,
        sessions: async_sessionmaker[AsyncSession],
        indexer: MailIndexer,
        *,
        years: int,
    ) -> None:
        self._gateway = gateway
        self._sessions = sessions
        self._indexer = indexer
        self._years = years

    async def __call__(self, place: Place) -> Step:
        org_id = place.organization_id
        async with self._gateway.directory() as d:
            conn = await d.connection(org_id, Channel.GMAIL)
            if conn is None or conn.connected_by_user_id is None:
                raise JobError("Gmail is not connected.", retryable=False)
            owner, mailbox = conn.connected_by_user_id, conn.external_account
        gmail = GmailClient(self._gateway.clients.workspace.api(owner))

        # The place is a moment, not a page of results: Gmail's page tokens expire.
        before: int | None = place.cursor.get("before")
        query = "-in:drafts -in:chats"  # Gmail leaves spam and the bin out itself
        if (floor := floor_of(self._years)) is not None:
            query += f" after:{int(floor.timestamp())}"
        if before is not None:
            query += f" before:{before + 1}"
        try:
            with channel_errors():
                ids = await gmail.search(query, limit=BATCH)
        except ChannelFailure as exc:
            raise JobError(exc.message, retryable=exc.retryable) from exc

        async with self._sessions() as db:
            stored = {
                k: as_utc(m.received_at)
                for k, m in (await MailStore(db).known(org_id, ids)).items()
            }
        imported, dates = 0, list(stored.values())
        for gmail_id in ids:
            if gmail_id in stored:
                continue
            received = await self._take(org_id, gmail, gmail_id, mailbox)
            if received is not None:
                dates.append(received)
                imported += 1

        oldest = min(dates, default=None)
        reached = int(oldest.timestamp()) if oldest else before
        moved = reached is not None and (before is None or reached < before)
        if not moved:
            if len(ids) < BATCH:
                return Step(place.cursor, imported, done=True, reached=oldest)
            reached = (before or int(datetime.now(UTC).timestamp())) - 1  # a second full of mail
        return Step({"before": reached}, imported, reached=oldest)

    async def _take(
        self, org_id: uuid.UUID, gmail: GmailClient, gmail_id: str, mailbox: str
    ) -> datetime | None:
        """One email; one that can't be read is left out, not in the way."""
        try:
            return await self._indexer.store_past(org_id, gmail, gmail_id, mailbox)
        except JobError as exc:
            if exc.retryable:
                raise
            logger.warning("past email skipped", extra={"error": exc.message})
        except Exception:
            logger.exception("past email skipped")
        return None
