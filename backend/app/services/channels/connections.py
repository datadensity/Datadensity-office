"""Which channels an organisation has connected, and who its members are on
them (platform database; tokens are encrypted and never reach Sheets)."""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.security import TokenCipher
from app.db.base import utc_now
from app.db.models import (
    Channel,
    ChannelConnection,
    ChannelIdentity,
    ConnectionStatus,
    Membership,
    User,
)

MAX_ERROR = 500


@dataclass(frozen=True)
class Member:
    user_id: uuid.UUID
    email: str
    name: str
    role: str

    @property
    def actor(self) -> str:
        return f"user:{self.email}"


def _member(m: Membership) -> Member:
    return Member(m.user_id, m.user.email.lower(), m.user.name or m.user.email, m.role)


class AccountInUse(ConflictError):
    code = "channel_account_in_use"


class ChannelDirectory:
    """Connections, identities and members, on one database session."""

    def __init__(self, db: AsyncSession, cipher: TokenCipher) -> None:
        self.db = db
        self._cipher = cipher

    # --- Connections ------------------------------------------------------------------

    async def connections(self, organization_id: uuid.UUID) -> list[ChannelConnection]:
        rows = await self.db.scalars(
            select(ChannelConnection).where(ChannelConnection.organization_id == organization_id)
        )
        return list(rows)

    async def connection(
        self, organization_id: uuid.UUID, channel: Channel
    ) -> ChannelConnection | None:
        return await self.db.scalar(
            select(ChannelConnection).where(
                ChannelConnection.organization_id == organization_id,
                ChannelConnection.channel == channel,
            )
        )

    async def require(self, organization_id: uuid.UUID, channel: Channel) -> ChannelConnection:
        conn = await self.connection(organization_id, channel)
        if conn is None:
            raise NotFoundError(f"{channel.title()} is not connected.")
        return conn

    async def by_account(self, channel: Channel, external_account: str) -> ChannelConnection | None:
        """Routes a webhook (Slack team id, WhatsApp phone number id) to its organisation."""
        return await self.db.scalar(
            select(ChannelConnection).where(
                ChannelConnection.channel == channel,
                ChannelConnection.external_account == external_account,
            )
        )

    async def active(self, channel: Channel) -> list[ChannelConnection]:
        rows = await self.db.scalars(
            select(ChannelConnection).where(ChannelConnection.channel == channel)
        )
        return list(rows)

    async def save(
        self,
        organization_id: uuid.UUID,
        channel: Channel,
        *,
        external_account: str,
        display_name: str,
        user_id: uuid.UUID,
        secret: str | None,
        settings: dict[str, Any],
    ) -> ChannelConnection:
        """Connect, or reconnect (replacing the token and settings)."""
        other = await self.by_account(channel, external_account)
        if other is not None and other.organization_id != organization_id:
            raise AccountInUse(
                f"This {channel.title()} account is already connected to another organisation."
            )
        conn = await self.connection(organization_id, channel)
        if conn is None:
            conn = ChannelConnection(organization_id=organization_id, channel=channel)
            self.db.add(conn)
        conn.external_account = external_account
        conn.display_name = display_name
        conn.connected_by_user_id = user_id
        conn.encrypted_secret = self._cipher.encrypt(secret) if secret else None
        conn.settings = json.dumps(settings, sort_keys=True)
        conn.status = ConnectionStatus.ACTIVE
        conn.last_error = None
        try:
            await self.db.flush()
        except IntegrityError:
            raise AccountInUse(
                f"This {channel.title()} account is already connected to another organisation."
            ) from None
        return conn

    async def remove(self, conn: ChannelConnection) -> None:
        await self.db.delete(conn)
        await self.db.flush()

    def secret(self, conn: ChannelConnection) -> str:
        if not conn.encrypted_secret:
            raise ConflictError(f"{conn.channel.title()} has no stored token. Reconnect it.")
        return self._cipher.decrypt(conn.encrypted_secret)

    @staticmethod
    def settings(conn: ChannelConnection) -> dict[str, Any]:
        return json.loads(conn.settings or "{}")

    async def update_settings(self, conn: ChannelConnection, **changes: Any) -> None:
        conn.settings = json.dumps(self.settings(conn) | changes, sort_keys=True)
        await self.db.flush()

    async def record_ok(self, conn: ChannelConnection, *, synced: bool = False) -> None:
        conn.status = ConnectionStatus.ACTIVE
        conn.last_error = None
        if synced:
            conn.last_sync_at = utc_now()
        await self.db.flush()

    async def record_error(self, conn: ChannelConnection, message: str) -> None:
        conn.status = ConnectionStatus.ERROR
        conn.last_error = message[:MAX_ERROR]
        await self.db.flush()

    # --- Members ----------------------------------------------------------------------

    async def members(self, organization_id: uuid.UUID) -> list[Member]:
        rows = await self.db.scalars(
            select(Membership).where(Membership.organization_id == organization_id)
        )
        return [_member(m) for m in rows]

    async def member(self, organization_id: uuid.UUID, user_id: uuid.UUID) -> Member | None:
        m = await self.db.scalar(
            select(Membership).where(
                Membership.organization_id == organization_id, Membership.user_id == user_id
            )
        )
        return _member(m) if m else None

    async def member_by_email(self, organization_id: uuid.UUID, email: str) -> Member | None:
        wanted = email.strip().lower()
        return next((m for m in await self.members(organization_id) if m.email == wanted), None)

    # --- Identities -------------------------------------------------------------------

    async def identity(
        self, organization_id: uuid.UUID, channel: Channel, address: str
    ) -> ChannelIdentity | None:
        return await self.db.scalar(
            select(ChannelIdentity).where(
                ChannelIdentity.organization_id == organization_id,
                ChannelIdentity.channel == channel,
                ChannelIdentity.address == address,
            )
        )

    async def identities_of(
        self, organization_id: uuid.UUID, user_id: uuid.UUID
    ) -> list[ChannelIdentity]:
        rows = await self.db.scalars(
            select(ChannelIdentity).where(
                ChannelIdentity.organization_id == organization_id,
                ChannelIdentity.user_id == user_id,
            )
        )
        return list(rows)

    async def address_of(
        self, organization_id: uuid.UUID, user_id: uuid.UUID, channel: Channel
    ) -> ChannelIdentity | None:
        return next(
            (i for i in await self.identities_of(organization_id, user_id) if i.channel == channel),
            None,
        )

    async def link(
        self, organization_id: uuid.UUID, user_id: uuid.UUID, channel: Channel, address: str
    ) -> ChannelIdentity:
        """One address per member and channel; an address belongs to one member."""
        taken = await self.identity(organization_id, channel, address)
        if taken is not None:
            if taken.user_id != user_id:
                raise ConflictError("That address is already linked to another member.")
            return taken
        await self.db.execute(
            delete(ChannelIdentity).where(
                ChannelIdentity.organization_id == organization_id,
                ChannelIdentity.user_id == user_id,
                ChannelIdentity.channel == channel,
            )
        )
        identity = ChannelIdentity(
            organization_id=organization_id, user_id=user_id, channel=channel, address=address
        )
        self.db.add(identity)
        await self.db.flush()
        return identity

    async def unlink(
        self, organization_id: uuid.UUID, user_id: uuid.UUID, channel: Channel
    ) -> None:
        await self.db.execute(
            delete(ChannelIdentity).where(
                ChannelIdentity.organization_id == organization_id,
                ChannelIdentity.user_id == user_id,
                ChannelIdentity.channel == channel,
            )
        )
        await self.db.flush()

    async def seen(self, identity: ChannelIdentity, at: datetime | None = None) -> None:
        identity.last_inbound_at = at or utc_now()
        await self.db.flush()

    async def user(self, user_id: uuid.UUID) -> User | None:
        return await self.db.get(User, user_id)
