"""The interface between Datadensity office and one accounting provider (plan §10).

```text
            AccountingSync (services/accounting/sync.py)
                          |
                 AccountingAdapter
          +---------------+---------------+
     XeroAdapter     (QuickBooks)     (TallyAdapter, via a local connector)
```

An adapter speaks the provider's API and nothing else: it never reads the
spreadsheet, never decides what to sync, and never stores tokens. Errors are
raised as `AccountingError` so the sync engine can tell what to retry.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol


class Provider(StrEnum):
    XERO = "xero"


class DocumentKind(StrEnum):
    SALE = "sale"  # a sales invoice (Xero ACCREC)
    BILL = "bill"  # a supplier bill (Xero ACCPAY): Datadensity office's expenses


class PostAs(StrEnum):
    """How documents arrive in the books. DRAFT leaves the final say to the
    accountant inside the accounting software; APPROVED posts them."""

    DRAFT = "draft"
    APPROVED = "approved"


class AccountingError(Exception):
    """A provider call failed. `retryable`: the same call may succeed later
    (timeouts, rate limits, outages). `revoked`: the connection is gone and a
    person must reconnect. Otherwise the request itself was refused."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        revoked: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.revoked = revoked
        self.retry_after = retry_after


@dataclass(frozen=True)
class Grant:
    access_token: str
    refresh_token: str
    expires_at: datetime


@dataclass(frozen=True)
class Tenant:
    """One organisation (a "tenant") in the accounting software."""

    id: str
    name: str
    connection_id: str  # the provider's id for this app ↔ tenant link
    updated_at: datetime | None = None


@dataclass(frozen=True)
class Session:
    """What every data call needs: a valid access token and the tenant."""

    access_token: str
    tenant_id: str


@dataclass(frozen=True)
class LedgerAccount:
    code: str
    name: str
    revenue: bool  # can take sales
    expense: bool  # can take costs


@dataclass(frozen=True)
class TaxRate:
    code: str  # the provider's tax type, e.g. Xero "OUTPUT2"
    name: str
    rate: Decimal  # percent, e.g. 18
    revenue: bool
    expense: bool


@dataclass(frozen=True)
class ContactData:
    name: str
    email: str | None = None
    phone: str | None = None
    tax_id: str | None = None


@dataclass(frozen=True)
class DocumentLine:
    description: str
    quantity: Decimal
    unit_price: Decimal
    account_code: str
    tax_code: str


@dataclass(frozen=True)
class AccountingDocument:
    kind: DocumentKind
    contact_id: str  # the provider's contact id
    number: str | None  # sales: our invoice number; bills: the supplier's bill number
    reference: str | None
    issue_date: date
    due_date: date | None
    currency: str
    lines: list[DocumentLine] = field(default_factory=list)
    post_as: PostAs = PostAs.DRAFT


@dataclass(frozen=True)
class PostedDocument:
    id: str
    number: str | None
    status: str  # the provider's status, as it reports it
    total: Decimal | None


class AccountingAdapter(Protocol):
    provider: Provider

    # Authorisation (OAuth 2.0 authorisation code flow).
    def authorize_url(self, state: str) -> str: ...
    async def exchange_code(self, code: str) -> Grant: ...
    async def refresh(self, refresh_token: str) -> Grant: ...
    async def tenants(self, access_token: str) -> list[Tenant]: ...
    async def disconnect(self, access_token: str, refresh_token: str, tenant: Tenant) -> None: ...

    # Reference data.
    async def accounts(self, session: Session) -> list[LedgerAccount]: ...
    async def tax_rates(self, session: Session) -> list[TaxRate]: ...

    # Records. `key` makes a create safe to retry (no duplicates).
    async def find_contact(self, session: Session, name: str) -> str | None: ...
    async def create_contact(self, session: Session, contact: ContactData, key: str) -> str: ...
    async def create_document(
        self, session: Session, document: AccountingDocument, key: str
    ) -> PostedDocument: ...
    async def void_document(self, session: Session, document_id: str) -> PostedDocument: ...
