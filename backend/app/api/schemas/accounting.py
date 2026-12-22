"""Response shapes for the accounting API."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel

from app.accounting.adapter import LedgerAccount, PostAs, TaxRate
from app.models.accounting import SyncEntity, SyncRecord, SyncStatus, SyncStep
from app.services.accounting.setup import AccountingOverview, ConnectionView, LedgerOptions


class LedgerSettingsOut(BaseModel):
    enabled: bool
    sync_from: date | None
    sales_account: str | None
    expense_account: str | None
    category_accounts: dict[str, str]
    post_as: PostAs


class AccountingConnectionOut(BaseModel):
    provider: str
    tenant_name: str
    status: str
    settings: LedgerSettingsOut
    connected_at: datetime
    last_sync_at: datetime | None
    last_error: str | None

    @classmethod
    def of(cls, v: ConnectionView) -> "AccountingConnectionOut":
        s = v.settings
        return cls(
            provider=v.provider,
            tenant_name=v.tenant_name,
            status=v.status,
            settings=LedgerSettingsOut(
                enabled=s.enabled,
                sync_from=s.sync_from,
                sales_account=s.sales_account,
                expense_account=s.expense_account,
                category_accounts=s.category_accounts,
                post_as=s.post_as,
            ),
            connected_at=v.connected_at,
            last_sync_at=v.last_sync_at,
            last_error=v.last_error,
        )


class AccountingOut(BaseModel):
    available: bool
    provider: str
    can_manage: bool
    redirect_uri: str
    connection: AccountingConnectionOut | None

    @classmethod
    def of(cls, o: AccountingOverview) -> "AccountingOut":
        return cls(
            available=o.available,
            provider=o.provider,
            can_manage=o.can_manage,
            redirect_uri=o.redirect_uri,
            connection=AccountingConnectionOut.of(o.connection) if o.connection else None,
        )


class LedgerOptionsOut(BaseModel):
    accounts: list[LedgerAccount]
    tax_rates: list[TaxRate]

    @classmethod
    def of(cls, o: LedgerOptions) -> "LedgerOptionsOut":
        return cls(accounts=o.accounts, tax_rates=o.tax_rates)


class SyncRecordOut(BaseModel):
    id: UUID
    version: int
    provider: str
    entity: SyncEntity
    entity_id: UUID
    label: str  # "Invoice INV-00012 · Acme"; empty when asked for one record
    external_ref: str | None
    external_number: str | None
    sync_status: SyncStatus
    last_error: str | None
    synced_at: datetime | None
    attempts: int
    updated_at: datetime
    history: list[SyncStep]

    @classmethod
    def of(cls, r: SyncRecord, label: str) -> "SyncRecordOut":
        return cls(
            label=label,
            id=r.id,
            version=r.version,
            provider=r.provider,
            entity=r.entity,
            entity_id=r.entity_id,
            external_ref=r.external_ref,
            external_number=r.external_number,
            sync_status=r.sync_status,
            last_error=r.last_error,
            synced_at=r.synced_at,
            attempts=r.attempts,
            updated_at=r.updated_at,
            history=list(reversed(r.history)),  # newest first
        )
