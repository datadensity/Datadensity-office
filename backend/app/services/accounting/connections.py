"""Stored accounting connections and their tokens (platform database).

Tokens are encrypted at rest and never reach the spreadsheet. The access
token is cached until shortly before it expires; refreshing replaces the
refresh token too (Xero rotates it), and is committed at once so a crash
can't leave the organisation holding a token Xero no longer accepts.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounting.adapter import AccountingAdapter, AccountingError, Grant, Session, Tenant
from app.accounting.mapping import LedgerSettings
from app.core.errors import ConflictError, NotFoundError
from app.core.security import TokenCipher
from app.db.base import utc_now
from app.db.models import AccountingConnection, ConnectionStatus

MAX_ERROR = 500
EARLY_REFRESH = timedelta(seconds=90)


class TenantInUse(ConflictError):
    code = "accounting_tenant_in_use"


def _aware(value: datetime | None) -> datetime | None:
    # SQLite returns naive datetimes; they are stored in UTC.
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


class AccountingConnections:
    def __init__(self, db: AsyncSession, cipher: TokenCipher, adapter: AccountingAdapter) -> None:
        self.db = db
        self._cipher = cipher
        self.adapter = adapter

    async def get(self, organization_id: uuid.UUID) -> AccountingConnection | None:
        return await self.db.scalar(
            select(AccountingConnection).where(
                AccountingConnection.organization_id == organization_id
            )
        )

    async def require(self, organization_id: uuid.UUID) -> AccountingConnection:
        conn = await self.get(organization_id)
        if conn is None:
            raise NotFoundError("No accounting software is connected.")
        return conn

    async def active(self) -> list[AccountingConnection]:
        rows = await self.db.scalars(
            select(AccountingConnection).where(
                AccountingConnection.status == ConnectionStatus.ACTIVE
            )
        )
        return list(rows)

    async def save(
        self,
        organization_id: uuid.UUID,
        *,
        tenant: Tenant,
        grant: Grant,
        user_id: uuid.UUID,
        settings: LedgerSettings,
    ) -> AccountingConnection:
        """Connect, or reconnect (new tokens; settings kept when it is the same tenant)."""
        other = await self.db.scalar(
            select(AccountingConnection).where(
                AccountingConnection.provider == self.adapter.provider,
                AccountingConnection.tenant_id == tenant.id,
            )
        )
        if other is not None and other.organization_id != organization_id:
            raise TenantInUse(
                f"{tenant.name} is already connected to another Datadensity office organisation."
            )
        conn = await self.get(organization_id)
        same_tenant = conn is not None and conn.tenant_id == tenant.id
        if conn is None:
            conn = AccountingConnection(organization_id=organization_id)
            self.db.add(conn)
        conn.provider = self.adapter.provider
        conn.tenant_id = tenant.id
        conn.tenant_name = tenant.name
        conn.connection_id = tenant.connection_id
        conn.connected_by_user_id = user_id
        conn.status = ConnectionStatus.ACTIVE
        conn.last_error = None
        if not same_tenant:
            conn.settings = json.dumps(settings.data(), sort_keys=True)
            conn.last_sync_at = None
        self._store(conn, grant)
        try:
            await self.db.flush()
        except IntegrityError:
            raise TenantInUse(
                f"{tenant.name} is already connected to another Datadensity office organisation."
            ) from None
        return conn

    # --- Tokens -----------------------------------------------------------------------

    def _store(self, conn: AccountingConnection, grant: Grant) -> None:
        conn.encrypted_refresh_token = self._cipher.encrypt(grant.refresh_token)
        conn.encrypted_access_token = self._cipher.encrypt(grant.access_token)
        conn.access_expires_at = grant.expires_at

    def refresh_token(self, conn: AccountingConnection) -> str:
        return self._cipher.decrypt(conn.encrypted_refresh_token)

    async def access_token(self, conn: AccountingConnection) -> str:
        """A valid access token, refreshed (and committed) when needed. A refused
        refresh marks the connection as needing to be reconnected."""
        expires = _aware(conn.access_expires_at)
        if conn.encrypted_access_token and expires and expires - EARLY_REFRESH > utc_now():
            return self._cipher.decrypt(conn.encrypted_access_token)
        try:
            grant = await self.adapter.refresh(self.refresh_token(conn))
        except AccountingError as exc:
            if exc.revoked:
                await self.mark(conn, exc.message, status=ConnectionStatus.ERROR)
            raise
        self._store(conn, grant)
        await self.db.commit()
        return grant.access_token

    async def session(self, conn: AccountingConnection) -> Session:
        return Session(await self.access_token(conn), conn.tenant_id)

    # --- State ------------------------------------------------------------------------

    @staticmethod
    def settings(conn: AccountingConnection) -> LedgerSettings:
        return LedgerSettings.of(json.loads(conn.settings or "{}"))

    async def set_settings(self, conn: AccountingConnection, settings: LedgerSettings) -> None:
        conn.settings = json.dumps(settings.data(), sort_keys=True)
        await self.db.commit()

    async def mark(
        self,
        conn: AccountingConnection,
        error: str | None,
        *,
        status: ConnectionStatus | None = None,
        synced: bool = False,
    ) -> None:
        conn.last_error = error[:MAX_ERROR] if error else None
        if status is not None:
            conn.status = status
        if synced:
            conn.last_sync_at = utc_now()
        await self.db.commit()

    async def remove(self, conn: AccountingConnection) -> None:
        await self.db.delete(conn)
        await self.db.commit()

    def tenant(self, conn: AccountingConnection) -> Tenant:
        return Tenant(conn.tenant_id, conn.tenant_name, conn.connection_id)
