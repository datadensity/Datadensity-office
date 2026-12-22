"""Sends approved records to the accounting software (plan §10; D-033).

One run compares the books in the spreadsheet with the AccountingSync tab:

- an invoice that is approved (or sent, part paid, paid), or an expense that
  is approved, dated on or after `sync_from` and not yet there → created,
  with its customer or vendor found by name or created first;
- one that was sent and is now cancelled → voided (deleted if still a draft);
- a refused attempt is retried by the next runs up to `MAX_AUTO_FAILURES`
  times (a person may have fixed the cause in the meantime), then waits for
  "Retry";
- a provider outage or rate limit stops the run; the job retries it.

Every attempt is recorded on the record's AccountingSync row first (PENDING),
and the create carries an idempotency key derived from that row, so a crash or
timeout between "sent" and "recorded" can never make a second invoice.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.accounting.adapter import AccountingAdapter, AccountingError, Session, TaxRate
from app.accounting.mapping import (
    LedgerSettings,
    MappingError,
    bill_document,
    cancelled,
    contact_data,
    idempotency_key,
    sale_document,
    syncable,
)
from app.db.base import utc_now
from app.models.accounting import MAX_HISTORY, SyncEntity, SyncRecord, SyncStatus, SyncStep
from app.models.contacts import Contact
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.lines import LineItem
from app.services.finance.context import FinanceContext

logger = logging.getLogger(__name__)

MAX_AUTO_FAILURES = 3
# Each record takes one to three calls; Xero allows about 60 a minute per tenant.
MAX_PER_RUN = 20
MAX_ERROR = 500

_NAMESPACE = uuid.UUID("6f4c2a8e-1d4b-4f60-9a51-3c2b7e0d9a11")


def unknown_vendor_id(organization_id: uuid.UUID) -> uuid.UUID:
    """A stable id for the contact that takes expenses without a vendor."""
    return uuid.uuid5(_NAMESPACE, f"{organization_id}:unknown-vendor")


@dataclass
class SyncReport:
    sent: int = 0
    voided: int = 0
    failed: int = 0
    remaining: bool = False  # more work than one run takes; queue another

    def summary(self) -> str:
        return f"{self.sent} sent, {self.voided} voided, {self.failed} failed"


@dataclass(frozen=True)
class _Work:
    action: str  # push | void
    entity: SyncEntity
    record: Invoice | Expense


class LedgerSync:
    def __init__(
        self,
        ctx: FinanceContext,
        adapter: AccountingAdapter,
        session: Session,
        settings: LedgerSettings,
    ) -> None:
        self._ctx = ctx
        self._org = ctx.organization_id
        self._adapter = adapter
        self._session = session
        self._settings = settings
        self._provider = adapter.provider.value
        self._rows: dict[tuple[str, uuid.UUID], SyncRecord] = {}
        self._rates: list[TaxRate] | None = None
        self._items: dict[str, list[Any]] = {}

    # --- Planning ---------------------------------------------------------------------

    async def run(self) -> SyncReport:
        report = SyncReport()
        if not self._settings.enabled:
            return report
        ctx = self._ctx
        invoices, expenses, customers, vendors, rows = await asyncio.gather(
            ctx.invoices.list(self._org),
            ctx.expenses.list(self._org),
            ctx.customers.list(self._org),
            ctx.vendors.list(self._org),
            ctx.accounting.list(self._org),
        )
        self._rows = {(r.entity, r.entity_id): r for r in rows if r.provider == self._provider}
        self._customers = {c.id: c for c in customers}
        self._vendors = {v.id: v for v in vendors}

        work = self.plan(invoices, expenses)
        report.remaining = len(work) > MAX_PER_RUN
        for item in work[:MAX_PER_RUN]:
            try:
                if item.action == "push":
                    await self._push(item.entity, item.record)
                    report.sent += 1
                else:
                    await self._void(item.entity, item.record)
                    report.voided += 1
            except MappingError as exc:
                await self._fail(item.entity, item.record, exc.message)
                report.failed += 1
            except AccountingError as exc:
                if exc.retryable or exc.revoked:
                    raise  # the job retries the run (or the connection needs a person)
                await self._fail(item.entity, item.record, exc.message)
                report.failed += 1
        return report

    def plan(self, invoices: Sequence[Invoice], expenses: Sequence[Expense]) -> list[_Work]:
        records: list[tuple[SyncEntity, Invoice | Expense]] = [
            *((SyncEntity.INVOICE, i) for i in invoices),
            *((SyncEntity.EXPENSE, e) for e in expenses),
        ]
        work = []
        for entity, record in records:
            row = self._rows.get((entity, record.id))
            if syncable(record) and self._settings.covers(record):
                if row is None or (row.external_ref is None and self._due(row)):
                    work.append(_Work("push", entity, record))
            elif cancelled(record) and self._voidable(row):
                work.append(_Work("void", entity, record))
        return sorted(work, key=lambda w: (_day(w.record), w.record.created_at))

    def _voidable(self, row: SyncRecord | None) -> bool:
        """Sent before (it has an id there) and not voided yet."""
        if row is None or not row.external_ref or row.sync_status == SyncStatus.VOIDED:
            return False
        return row.sync_status == SyncStatus.SYNCED or self._due(row)

    @staticmethod
    def _due(row: SyncRecord) -> bool:
        if row.sync_status == SyncStatus.PENDING:
            return True  # interrupted, or a person asked to retry
        return row.sync_status == SyncStatus.FAILED and row.failures < MAX_AUTO_FAILURES

    # --- Sending ----------------------------------------------------------------------

    async def _push(self, entity: SyncEntity, record: Invoice | Expense) -> None:
        if isinstance(record, Invoice):
            contact = self._customers.get(record.customer_id)
            if contact is None:
                raise MappingError("The invoice's customer is missing from the Customers tab.")
            lines = await self._lines("invoice", record.id, record.line_set_id)
        else:
            contact = self._vendors.get(record.vendor_id) if record.vendor_id else None
            lines = await self._lines("expense", record.id, record.line_set_id)

        rates = await self._tax_rates()
        row = self._rows.get((entity, record.id))
        failures = row.failures if row else 0
        contact_id = await self._contact(
            SyncEntity.CUSTOMER if isinstance(record, Invoice) else SyncEntity.VENDOR,
            contact,
            failures,
        )
        build = sale_document if isinstance(record, Invoice) else bill_document
        document = build(
            record,  # type: ignore[arg-type]
            lines,
            contact_id=contact_id,
            settings=self._settings,
            rates=rates,
        )

        row = await self._save(
            entity,
            record.id,
            SyncStatus.PENDING,
            "Sending.",
            entity_version=record.version,
            attempts=(row.attempts if row else 0) + 1,
        )
        key = idempotency_key(self._org, entity, record.id, row.failures)
        posted = await self._adapter.create_document(self._session, document, key)
        note = f"Created as {posted.number or posted.id} ({posted.status.lower()})."
        if posted.total is not None and posted.total != record.total:
            note += f" Its total there is {posted.total}, here {record.total}: check the tax."
        await self._save(
            entity,
            record.id,
            SyncStatus.SYNCED,
            note,
            external_ref=posted.id,
            external_number=posted.number,
            synced_at=utc_now(),
            last_error=None,
        )

    async def _void(self, entity: SyncEntity, record: Invoice | Expense) -> None:
        row = self._rows[(entity, record.id)]
        posted = await self._adapter.void_document(self._session, row.external_ref or "")
        await self._save(
            entity,
            record.id,
            SyncStatus.VOIDED,
            f"Cancelled here; {posted.status.lower()} there.",
            entity_version=record.version,
            last_error=None,
            synced_at=utc_now(),
        )

    async def _fail(self, entity: SyncEntity, record: Invoice | Expense, message: str) -> None:
        row = self._rows.get((entity, record.id))
        attempts = row.attempts if row else 0
        if row is None or row.sync_status != SyncStatus.PENDING:
            attempts += 1  # refused before anything was sent (PENDING counted it already)
        await self._save(
            entity,
            record.id,
            SyncStatus.FAILED,
            message,
            entity_version=record.version,
            attempts=attempts,
            failures=(row.failures if row else 0) + 1,
            last_error=message[:MAX_ERROR],
        )

    # --- Contacts, lines, tax rates ---------------------------------------------------

    async def _contact(self, entity: SyncEntity, contact: Contact | None, failures: int) -> str:
        """The provider's contact for this customer or vendor: mapped before,
        found by name (names are unique there), or created."""
        contact_id = contact.id if contact else unknown_vendor_id(self._org)
        row = self._rows.get((entity, contact_id))
        if row is not None and row.sync_status == SyncStatus.SYNCED and row.external_ref:
            return row.external_ref
        data = contact_data(contact)
        found = await self._adapter.find_contact(self._session, data.name)
        if found is None:
            key = idempotency_key(self._org, entity, contact_id, failures)
            found = await self._adapter.create_contact(self._session, data, key)
            note = "Created there."
        else:
            note = "Matched by name to an existing contact."
        await self._save(
            entity,
            contact_id,
            SyncStatus.SYNCED,
            note,
            external_ref=found,
            synced_at=utc_now(),
            entity_version=contact.version if contact else None,
            last_error=None,
        )
        return found

    async def _lines(
        self, kind: str, parent_id: uuid.UUID, line_set_id: uuid.UUID
    ) -> list[LineItem]:
        if kind not in self._items:
            repo = self._ctx.invoice_items if kind == "invoice" else self._ctx.expense_items
            self._items[kind] = await repo.list(self._org)
        parent = f"{kind}_id"
        lines = [
            i
            for i in self._items[kind]
            if getattr(i, parent) == parent_id and i.line_set_id == line_set_id
        ]
        return sorted(lines, key=lambda i: i.position)

    async def _tax_rates(self) -> list[TaxRate]:
        if self._rates is None:
            self._rates = await self._adapter.tax_rates(self._session)
        return self._rates

    # --- The AccountingSync tab -------------------------------------------------------

    async def _save(
        self, entity: SyncEntity, entity_id: uuid.UUID, status: SyncStatus, note: str, **fields: Any
    ) -> SyncRecord:
        step = SyncStep(at=utc_now(), status=status, note=note[:MAX_ERROR])
        repo = self._ctx.accounting
        async with self._ctx.lock(self._org):
            row = self._rows.get((entity, entity_id))
            if row is None:
                saved = await repo.create(
                    SyncRecord(
                        organization_id=self._org,
                        provider=self._provider,
                        entity=entity,
                        entity_id=entity_id,
                        sync_status=status,
                        history=[step],
                        **fields,
                    )
                )
            else:
                current = await repo.get(self._org, row.id)
                history = [*current.history, step][-MAX_HISTORY:]
                saved = await repo.update(
                    current.model_copy(
                        update={**fields, "sync_status": status, "history": history}
                    ),
                    expected_version=current.version,
                )
        self._rows[(entity, entity_id)] = saved
        return saved


def _day(record: Invoice | Expense):
    return record.issue_date if isinstance(record, Invoice) else record.expense_date
