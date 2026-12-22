"""Connecting the accounting software and choosing how records land there.

Owners and admins connect, change settings, sync and disconnect; every member
can see the connection and the sync log. Connecting is a browser redirect
(OAuth 2.0): /integrations/xero/connect → Xero → /integrations/xero/callback.
Syncing starts off; it is turned on in the settings once the accounts are right.
"""

import asyncio
import logging
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounting.adapter import (
    AccountingAdapter,
    AccountingError,
    LedgerAccount,
    PostAs,
    Session,
    TaxRate,
)
from app.accounting.mapping import UNKNOWN_VENDOR, LedgerSettings, default_settings
from app.core.config import Settings
from app.core.errors import ConflictError, DomainValidationError, PermissionDeniedError
from app.core.security import InvalidSignedValue, Signer, TokenCipher
from app.db.models import AccountingConnection, ConnectionStatus, User
from app.jobs.queue import JobQueue
from app.models.accounting import SyncRecord, SyncStatus
from app.services.accounting.connections import AccountingConnections
from app.services.accounting.events import queue_sync
from app.services.accounting.sync import unknown_vendor_id
from app.services.finance.context import FinanceContext
from app.services.organization_service import MANAGERS, OrganizationService

logger = logging.getLogger(__name__)

STATE_MAX_AGE = 600


class AccountingFailed(ConflictError):
    code = "accounting_failed"


@dataclass(frozen=True)
class ConnectionView:
    provider: str
    tenant_name: str
    status: str
    settings: LedgerSettings
    connected_at: datetime
    last_sync_at: datetime | None
    last_error: str | None


@dataclass(frozen=True)
class AccountingOverview:
    available: bool  # the server has Xero app credentials
    provider: str
    can_manage: bool
    redirect_uri: str
    connection: ConnectionView | None = None


@dataclass(frozen=True)
class LedgerOptions:
    accounts: list[LedgerAccount] = field(default_factory=list)
    tax_rates: list[TaxRate] = field(default_factory=list)


class SettingsInput(BaseModel):
    enabled: bool
    sync_from: date | None = None
    sales_account: str | None = None
    expense_account: str | None = None
    category_accounts: dict[str, str] = {}
    post_as: PostAs = PostAs.DRAFT


def _view(conn: AccountingConnection, settings: LedgerSettings) -> ConnectionView:
    return ConnectionView(
        provider=conn.provider,
        tenant_name=conn.tenant_name,
        status=conn.status,
        settings=settings,
        connected_at=conn.created_at,
        last_sync_at=conn.last_sync_at,
        last_error=conn.last_error,
    )


class AccountingSetup:
    def __init__(
        self,
        db: AsyncSession,
        cipher: TokenCipher,
        adapter: AccountingAdapter,
        queue: JobQueue | None,
        settings: Settings,
    ) -> None:
        self._conns = AccountingConnections(db, cipher, adapter)
        self._adapter = adapter
        self._orgs = OrganizationService(db)
        self._queue = queue
        self._settings = settings
        self._signer = Signer(settings.secret_key, salt="xero-connect")

    async def _manager(self, user: User, org_id: uuid.UUID):
        return await self._orgs.get_membership(user, org_id, roles=MANAGERS)

    async def overview(self, user: User, org_id: uuid.UUID) -> AccountingOverview:
        membership = await self._orgs.get_membership(user, org_id)
        conn = await self._conns.get(org_id)
        return AccountingOverview(
            available=self._settings.xero_enabled,
            provider=self._adapter.provider.value,
            can_manage=membership.role in MANAGERS,
            redirect_uri=self._settings.xero_redirect_uri,
            connection=_view(conn, self._conns.settings(conn)) if conn else None,
        )

    # --- Connect ----------------------------------------------------------------------

    async def start(self, user: User, org_id: uuid.UUID, next_path: str) -> str:
        if not self._settings.xero_enabled:
            raise ConflictError("Xero is not configured on this server (see docs/setup/xero.md).")
        await self._manager(user, org_id)
        state = self._signer.dumps(
            {"o": str(org_id), "u": str(user.id), "n": next_path, "r": secrets.token_hex(8)}
        )
        return self._adapter.authorize_url(state)

    def read_state(self, state: str | None) -> tuple[uuid.UUID, uuid.UUID, str]:
        if not state:
            raise PermissionDeniedError("The Xero connect link is invalid.")
        try:
            data = self._signer.loads(state, STATE_MAX_AGE)
        except InvalidSignedValue:
            raise PermissionDeniedError("The Xero connect link expired. Try again.") from None
        return uuid.UUID(data["o"]), uuid.UUID(data["u"]), str(data.get("n") or "/integrations")

    async def finish(self, user: User, org_id: uuid.UUID, code: str) -> ConnectionView:
        """Exchange the code, take the organisation just authorised in Xero
        (the most recently updated connection), and pick default accounts."""
        membership = await self._manager(user, org_id)
        try:
            grant = await self._adapter.exchange_code(code)
            tenants = await self._adapter.tenants(grant.access_token)
            if not tenants:
                raise AccountingFailed("No Xero organisation was authorised.")
            tenant = max(tenants, key=lambda t: t.updated_at.timestamp() if t.updated_at else 0)
            accounts = await self._adapter.accounts(Session(grant.access_token, tenant.id))
        except AccountingError as exc:
            raise AccountingFailed(f"Xero didn't complete the connection: {exc.message}") from exc
        today = datetime.now(ZoneInfo(membership.organization.timezone)).date()
        conn = await self._conns.save(
            org_id,
            tenant=tenant,
            grant=grant,
            user_id=user.id,
            settings=default_settings(accounts, today),
        )
        await self._conns.db.commit()
        logger.info("accounting connected", extra={"organization_id": str(org_id)})
        return _view(conn, self._conns.settings(conn))

    # --- Settings ---------------------------------------------------------------------

    async def options(self, user: User, org_id: uuid.UUID) -> LedgerOptions:
        await self._manager(user, org_id)
        conn = await self._conns.require(org_id)
        try:
            session = await self._conns.session(conn)
            accounts = await self._adapter.accounts(session)
            rates = await self._adapter.tax_rates(session)
        except AccountingError as exc:
            raise AccountingFailed(f"Couldn't read from Xero: {exc.message}") from exc
        return LedgerOptions(
            accounts=sorted(accounts, key=lambda a: a.code),
            tax_rates=sorted(rates, key=lambda r: (r.rate, r.code)),
        )

    async def update_settings(
        self, user: User, org_id: uuid.UUID, data: SettingsInput
    ) -> ConnectionView:
        options = await self.options(user, org_id)
        revenue = {a.code for a in options.accounts if a.revenue}
        expense = {a.code for a in options.accounts if a.expense}
        if data.sales_account and data.sales_account not in revenue:
            raise DomainValidationError("Choose a revenue account in Xero for invoices.")
        if data.expense_account and data.expense_account not in expense:
            raise DomainValidationError("Choose an expense account in Xero for expenses.")
        mapped = {k: v for k, v in data.category_accounts.items() if v}
        if any(code not in expense for code in mapped.values()):
            raise DomainValidationError("Each category must map to an expense account in Xero.")
        if data.enabled and not (data.sales_account and data.expense_account):
            raise DomainValidationError("Choose both accounts before turning syncing on.")
        conn = await self._conns.require(org_id)
        was_on = self._conns.settings(conn).enabled
        settings = LedgerSettings(
            enabled=data.enabled,
            sync_from=data.sync_from,
            sales_account=data.sales_account,
            expense_account=data.expense_account,
            category_accounts=mapped,
            post_as=data.post_as,
        )
        await self._conns.set_settings(conn, settings)
        if settings.enabled and not was_on:
            await queue_sync(self._queue, org_id)
        return _view(conn, settings)

    async def sync_now(self, user: User, org_id: uuid.UUID) -> None:
        await self._manager(user, org_id)
        conn = await self._conns.require(org_id)
        if conn.status != ConnectionStatus.ACTIVE:
            raise ConflictError("Reconnect Xero first.")
        if not self._conns.settings(conn).enabled:
            raise ConflictError("Turn syncing on first.")
        await queue_sync(self._queue, org_id)

    async def disconnect(self, user: User, org_id: uuid.UUID) -> None:
        await self._manager(user, org_id)
        conn = await self._conns.require(org_id)
        try:
            access = await self._conns.access_token(conn)
            await self._adapter.disconnect(
                access, self._conns.refresh_token(conn), self._conns.tenant(conn)
            )
        except AccountingError as exc:
            logger.info("xero disconnect incomplete", extra={"reason": exc.message})
        await self._conns.remove(conn)


# --- The sync log (AccountingSync tab) ----------------------------------------------------


async def sync_log(
    ctx: FinanceContext,
    *,
    status: SyncStatus | None = None,
    entity_id: uuid.UUID | None = None,
) -> list[tuple[SyncRecord, str]]:
    """Rows of the AccountingSync tab, newest change first, each with a label a
    person can read ("Invoice INV-00012 · Acme"). One record's rows (entity_id)
    skip the labels, which read four more tabs."""
    org = ctx.organization_id
    rows = await ctx.accounting.list(org)
    rows = [
        r
        for r in rows
        if (status is None or r.sync_status == status)
        and (entity_id is None or r.entity_id == entity_id)
    ]
    rows.sort(key=lambda r: r.updated_at, reverse=True)
    if entity_id is not None:
        return [(r, "") for r in rows]
    invoices, expenses, customers, vendors = await asyncio.gather(
        ctx.invoices.list(org),
        ctx.expenses.list(org),
        ctx.customers.list(org),
        ctx.vendors.list(org),
    )
    names = {c.id: c.name for c in [*customers, *vendors]}
    labels: dict[uuid.UUID, str] = dict(names)
    for i in invoices:
        labels[i.id] = (
            f"Invoice {i.invoice_number} · {names.get(i.customer_id, 'unknown customer')}"
        )
    for e in expenses:
        vendor = names.get(e.vendor_id) if e.vendor_id else None
        labels[e.id] = f"Expense {e.expense_date.isoformat()} · {vendor or e.category}"
    labels[unknown_vendor_id(org)] = UNKNOWN_VENDOR
    return [(r, labels.get(r.entity_id, f"{r.entity.title()} (deleted)")) for r in rows]


async def retry(ctx: FinanceContext, queue: JobQueue | None, row_id: uuid.UUID) -> SyncRecord:
    """Put a failed record back in line for the next sync, and queue one."""
    if not ctx.is_manager:
        raise PermissionDeniedError("Only owners and admins can retry a sync.")
    async with ctx.lock(ctx.organization_id):
        row = await ctx.accounting.get(ctx.organization_id, row_id)
        if row.sync_status != SyncStatus.FAILED:
            raise ConflictError("Only failed records can be retried.")
        saved = await ctx.accounting.update(
            row.model_copy(update={"sync_status": SyncStatus.PENDING}),
            expected_version=row.version,
        )
    await queue_sync(queue, ctx.organization_id)
    return saved
