"""One interface to the three channels for the pipeline and the notifier:
who sent a message, fetch its files, answer in the same conversation.

Errors from Slack, Meta and Google come out as `ChannelFailure(retryable=...)`
so callers handle every channel the same way.
"""

import contextlib
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.email_pdf import EMAIL_BODY, email_pdf
from app.core.errors import AppError
from app.core.security import TokenCipher
from app.db.models import Channel, ChannelConnection
from app.integrations.gmail import GmailClient
from app.integrations.google_api import GoogleApiError, GoogleReauthRequired, GoogleTransientError
from app.integrations.slack import SlackClient, SlackError
from app.integrations.whatsapp import WhatsAppClient, WhatsAppError
from app.models.messages import Attachment, Source
from app.services.channels.connections import ChannelDirectory, Member
from app.services.spreadsheet_service import GoogleWorkspace

logger = logging.getLogger(__name__)

CHANNEL_OF = {
    Source.GMAIL: Channel.GMAIL,
    Source.SLACK: Channel.SLACK,
    Source.WHATSAPP: Channel.WHATSAPP,
}


class ChannelFailure(Exception):
    def __init__(self, message: str, *, retryable: bool, revoked: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.revoked = revoked


@contextlib.contextmanager
def channel_errors() -> Iterator[None]:
    """Maps each provider's errors to ChannelFailure."""
    try:
        yield
    except SlackError as exc:
        raise ChannelFailure(exc.message, retryable=exc.retryable, revoked=exc.revoked) from exc
    except WhatsAppError as exc:
        raise ChannelFailure(exc.message, retryable=exc.retryable, revoked=exc.revoked) from exc
    except GoogleReauthRequired as exc:
        raise ChannelFailure(
            "Google access was revoked. Reconnect Gmail.", retryable=False, revoked=True
        ) from exc
    except GoogleTransientError as exc:
        raise ChannelFailure(exc.message, retryable=True) from exc
    except GoogleApiError as exc:
        raise ChannelFailure(exc.message, retryable=False) from exc


@dataclass(frozen=True)
class ChannelClients:
    slack: SlackClient
    whatsapp: WhatsAppClient
    workspace: GoogleWorkspace


class ChannelGateway:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: TokenCipher,
        clients: ChannelClients,
        *,
        max_bytes: int,
    ) -> None:
        self._sessions = session_factory
        self._cipher = cipher
        self.clients = clients
        self._max_bytes = max_bytes

    @contextlib.asynccontextmanager
    async def directory(self) -> AsyncIterator[ChannelDirectory]:
        """A directory on its own session, committed on success."""
        async with self._sessions() as db:
            yield ChannelDirectory(db, self._cipher)
            await db.commit()

    async def _connection(
        self, d: ChannelDirectory, org: uuid.UUID, channel: Channel
    ) -> ChannelConnection:
        conn = await d.connection(org, channel)
        if conn is None:
            raise ChannelFailure(f"{channel.title()} is no longer connected.", retryable=False)
        return conn

    # --- Who sent it ------------------------------------------------------------------

    async def identify(self, org: uuid.UUID, source: Source, sender: str) -> Member | None:
        """The member behind a sender address, or None for anyone else."""
        channel = CHANNEL_OF[source]
        async with self.directory() as d:
            if source == Source.GMAIL:
                return await d.member_by_email(org, sender)
            identity = await d.identity(org, channel, sender)
            if identity is not None:
                await d.seen(identity)
                return await d.member(org, identity.user_id)
            if source != Source.SLACK:
                return None
            # Slack: match the workspace user to a member by their email.
            conn = await self._connection(d, org, channel)
            with channel_errors():
                person = await self.clients.slack.user(d.secret(conn), sender)
            if person.is_bot or not person.email:
                return None
            member = await d.member_by_email(org, person.email)
            if member is not None:
                await d.seen(await d.link(org, member.user_id, channel, sender))
            return member

    # --- Files ------------------------------------------------------------------------

    async def fetch(self, org: uuid.UUID, source: Source, attachment: Attachment) -> bytes:
        async with self.directory() as d:
            conn = await self._connection(d, org, CHANNEL_OF[source])
            token = d.secret(conn) if source != Source.GMAIL else ""
            owner = conn.connected_by_user_id
        with channel_errors():
            match source:
                case Source.GMAIL:
                    if owner is None:
                        raise ChannelFailure("Reconnect Gmail.", retryable=False, revoked=True)
                    message_id, _, attachment_id = attachment.ref.partition(":")
                    gmail = GmailClient(self.clients.workspace.api(owner))
                    if attachment_id == EMAIL_BODY:  # the email itself, as a PDF (D-056)
                        m = await gmail.message(message_id)
                        content = email_pdf(
                            sender=f"{m.from_name} <{m.from_address}>".strip(),
                            subject=m.subject,
                            received_at=m.received_at,
                            text=m.text,
                        )
                    else:
                        content = await gmail.attachment(message_id, attachment_id)
                case Source.SLACK:
                    content = await self.clients.slack.download(
                        token, attachment.ref, max_bytes=self._max_bytes
                    )
                case Source.WHATSAPP:
                    media = await self.clients.whatsapp.media(token, attachment.ref)
                    content = await self.clients.whatsapp.download(
                        token, media.url, max_bytes=self._max_bytes
                    )
        return content

    # --- Answering --------------------------------------------------------------------

    async def reply(
        self, org: uuid.UUID, source: Source, reply_to: dict[str, str], text: str
    ) -> None:
        """Answer in the conversation the message came from (not on Gmail: read-only)."""
        if source == Source.GMAIL or not reply_to or not text:
            return
        async with self.directory() as d:
            conn = await self._connection(d, org, CHANNEL_OF[source])
            token = d.secret(conn)
            phone_number_id = conn.external_account
        with channel_errors():
            if source == Source.SLACK:
                await self.clients.slack.post(
                    token, reply_to["channel"], text, thread_ts=reply_to.get("thread_ts") or None
                )
            else:
                await self.clients.whatsapp.send_text(
                    token,
                    phone_number_id,
                    reply_to["to"],
                    text,
                    reply_to=reply_to.get("message_id") or None,
                )


def describe(exc: Exception) -> str:
    if isinstance(exc, ChannelFailure | AppError):
        return exc.message
    return "Unexpected error"
