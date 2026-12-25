"""Google Sheets implementation of `Repository[T]` (plan §3.4–3.6).

One instance serves one entity (tab) of one organisation's spreadsheet.

Guarantees, and how they are kept:
- Identity by UUID, never row number: every operation looks the row up by `id`.
- One writer per organisation: writes run under the organisation's write lock.
- No duplicate rows: `create` refuses an `id` that already exists. New rows go
  to an exact range just below the last used row, so a retry after a lost
  response rewrites the same cells instead of adding a second row (`_append`).
- Idempotent creates: an optional idempotency key maps to the created record.
- No lost updates: `update` requires the version the caller read.
- Manual edits: rows whose `row_hash` no longer matches are logged and reported
  by the integrity check; their (edited) values are still returned.
- Audit trail: every write appends an AuditLog row (best effort, see `_audit`).
  Child rows (line items) are written with `audited=False`; their parent's
  audit event records the change.
- Deletes are by id, never by a remembered row number: rows are re-located
  immediately before deleting, and again before any retry (`delete_many`).
"""

import asyncio
import logging
import uuid
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.core.errors import AppError, ConflictError, NotFoundError
from app.integrations.google_api import GoogleApiError, GoogleTransientError, RetryPolicy
from app.models.audit import AuditEvent
from app.models.base import BaseRecord, utc_now
from app.storage import codec
from app.storage.codec import Cells
from app.storage.idempotency import IdempotencyStore
from app.storage.locks import WriteLock
from app.storage.schema import AUDIT_TAB, TabSchema
from app.storage.sheets_client import SheetsClient

logger = logging.getLogger(__name__)

# Aliases: inside SheetsRepository the method named `list` shadows the builtin.
Header = list[str]
GROW_ROWS = 500  # added at a time when a tab is full
_list = list


class SpreadsheetNeedsRepair(AppError):
    status_code = 409
    code = "spreadsheet_needs_repair"


@dataclass(frozen=True)
class Row:
    number: int  # 1-based sheet row; only valid until the next write
    cells: Cells


@dataclass(frozen=True)
class Table:
    header: list[str]
    rows: list[Row]
    last_row: int = 1  # the last used row number (1 = only the header)

    def find(self, record_id: uuid.UUID) -> list[Row]:
        rid = str(record_id)
        return [r for r in self.rows if r.cells.get("id") == rid]


async def read_table(sheets: SheetsClient, spreadsheet_id: str, tab: TabSchema) -> Table:
    values = await sheets.get_values(spreadsheet_id, codec.tab_range(tab.name))
    header = codec.header_keys(values[0]) if values else []
    missing = [c for c in tab.columns if c not in header]
    if missing:
        raise SpreadsheetNeedsRepair(
            f"The '{tab.name}' sheet is missing columns. Repair the spreadsheet from Integrations.",
            details={"tab": tab.name, "missing_columns": missing},
        )
    rows = []
    for offset, raw in enumerate(values[1:], start=2):
        if not any(raw):
            continue  # blank row left by a manual deletion
        padded = raw + [""] * (len(header) - len(raw))
        rows.append(Row(offset, dict(zip(header, padded, strict=False))))
    return Table(header, rows, last_row=max(len(values), 1))


class SheetsRepository[T: BaseRecord]:
    def __init__(
        self,
        *,
        sheets: SheetsClient,
        spreadsheet_id: str,
        tab: TabSchema,
        model: type[T],
        write_lock: WriteLock,
        idempotency: IdempotencyStore,
        actor: str,
        retry: RetryPolicy | None = None,
        audited: bool = True,
    ) -> None:
        unknown = set(model.model_fields) - set(tab.columns)
        if unknown:
            raise ValueError(f"{model.__name__} fields not in tab {tab.name}: {sorted(unknown)}")
        self._sheets = sheets
        self._sid = spreadsheet_id
        self._tab = tab
        self._model = model
        self._lock = write_lock
        self._idempotency = idempotency
        self._actor = actor
        self._retry = retry or RetryPolicy()
        self._audited = audited
        self._audit_header: Header | None = None
        self._sheet_id: int | None = None

    # --- Reads ------------------------------------------------------------------------

    async def get(self, organization_id: uuid.UUID, record_id: uuid.UUID) -> T:
        table = await read_table(self._sheets, self._sid, self._tab)
        return self._single(table, organization_id, record_id)[1]

    async def list(self, organization_id: uuid.UUID) -> list[T]:
        table = await read_table(self._sheets, self._sid, self._tab)
        return [record for _, record in self._records(table, organization_id)]

    async def existing(self, organization_id: uuid.UUID, idempotency_key: str) -> T | None:
        """The record an earlier create with this idempotency key produced, if any."""
        record_id = await self._idempotency.lookup(organization_id, idempotency_key)
        return None if record_id is None else await self.get(organization_id, record_id)

    # --- Writes -----------------------------------------------------------------------

    async def create(self, record: T, *, idempotency_key: str | None = None) -> T:
        org = record.organization_id
        async with self._lock(org):
            if idempotency_key:
                existing_id = await self._idempotency.lookup(org, idempotency_key)
                if existing_id is not None:
                    return await self.get(org, existing_id)

            table = await read_table(self._sheets, self._sid, self._tab)
            if table.find(record.id):
                raise ConflictError(
                    f"{self._tab.name} record already exists", details={"id": str(record.id)}
                )
            cells = codec.encode(self._tab, record)
            await self._append(self._tab, table.header, [cells], after_row=table.last_row)

            if idempotency_key:
                await self._idempotency.save(org, idempotency_key, self._tab.name, record.id)
            await self._audit(record, "create", {})
            return record

    async def create_many(self, records: Sequence[T]) -> _list[T]:
        """Append several new records of one organisation in a single request.

        Meant for child rows written together (line items). All-or-nothing on
        Google's side: one append request writes every row or none.
        """
        if not records:
            return []
        org = records[0].organization_id
        if any(r.organization_id != org for r in records):
            raise ValueError("create_many: records belong to different organisations")
        async with self._lock(org):
            table = await read_table(self._sheets, self._sid, self._tab)
            clashes = [str(r.id) for r in records if table.find(r.id)]
            if clashes:
                raise ConflictError(
                    f"{self._tab.name} records already exist", details={"ids": clashes}
                )
            rows = [codec.encode(self._tab, r) for r in records]
            await self._append(self._tab, table.header, rows, after_row=table.last_row)
            for record in records:
                await self._audit(record, "create", {})
            return list(records)

    async def delete_many(
        self, organization_id: uuid.UUID, record_ids: Iterable[uuid.UUID]
    ) -> None:
        """Delete the rows of these records (missing ids are ignored).

        Row positions are looked up again right before each attempt, because
        deleting by position is not idempotent: a blind retry after a timeout
        could remove a row that slid into the deleted one's place.
        """
        ids = {str(i) for i in record_ids}
        if not ids:
            return
        org = str(organization_id)
        async with self._lock(organization_id):
            for attempt in range(self._retry.max_attempts):
                table = await read_table(self._sheets, self._sid, self._tab)
                doomed = [
                    r
                    for r in table.rows
                    if r.cells.get("id") in ids and r.cells.get("organization_id") == org
                ]
                if not doomed:
                    return
                sheet_id = await self._tab_sheet_id()
                requests = [
                    {
                        "deleteDimension": {
                            "range": {
                                "sheetId": sheet_id,
                                "dimension": "ROWS",
                                "startIndex": r.number - 1,
                                "endIndex": r.number,
                            }
                        }
                    }
                    # Bottom-up, so earlier deletions don't shift later positions.
                    for r in sorted(doomed, key=lambda r: r.number, reverse=True)
                ]
                try:
                    await self._sheets.batch_update(self._sid, requests, retry=False)
                except GoogleTransientError:
                    if attempt + 1 == self._retry.max_attempts:
                        raise
                    await asyncio.sleep(self._retry.delay(attempt))
                    continue
                for row in doomed:
                    record = self._decode(row)
                    if record is not None:
                        await self._audit(record, "delete", {})
                return

    async def update(self, record: T, *, expected_version: int) -> T:
        org = record.organization_id
        async with self._lock(org):
            table = await read_table(self._sheets, self._sid, self._tab)
            row, current = self._single(table, org, record.id)
            if current.version != expected_version:
                raise ConflictError(
                    f"{self._tab.name} record was changed by someone else",
                    details={
                        "expected_version": expected_version,
                        "actual_version": current.version,
                    },
                )
            updated = record.model_copy(
                update={
                    "version": current.version + 1,
                    "created_at": current.created_at,
                    "updated_at": utc_now(),
                }
            )
            cells = codec.encode(self._tab, updated, existing=row.cells)
            await self._sheets.update(
                self._sid,
                codec.row_range(self._tab.name, row.number, len(table.header)),
                [[cells.get(h, "") for h in table.header]],
            )
            await self._audit(updated, "update", _diff(current, updated))
            return updated

    # --- Internals --------------------------------------------------------------------

    def _records(self, table: Table, organization_id: uuid.UUID) -> Iterator[tuple[Row, T]]:
        org = str(organization_id)
        for row in table.rows:
            if row.cells.get("organization_id") != org:
                continue
            record = self._decode(row)
            if record is not None:
                yield row, record

    def _single(
        self, table: Table, organization_id: uuid.UUID, record_id: uuid.UUID
    ) -> tuple[Row, T]:
        matches = [
            (row, rec) for row, rec in self._records(table, organization_id) if rec.id == record_id
        ]
        if not matches:
            raise NotFoundError(
                f"{self._tab.name} record not found", details={"id": str(record_id)}
            )
        if len(matches) > 1:
            raise ConflictError(
                f"Duplicate {self._tab.name} rows share this id. Run an integrity check.",
                details={"id": str(record_id), "rows": [r.number for r, _ in matches]},
            )
        return matches[0]

    def _decode(self, row: Row) -> T | None:
        if codec.is_manually_edited(self._tab, row.cells):
            logger.warning(
                "row edited outside Datadensity office",
                extra={"tab": self._tab.name, "row": row.number, "id": row.cells.get("id")},
            )
        try:
            return codec.decode(self._model, row.cells)
        except (ValidationError, ValueError):
            # Skipped, never guessed at. The integrity check lists it for a human.
            logger.warning(
                "unreadable row skipped", extra={"tab": self._tab.name, "row": row.number}
            )
            return None

    async def _tab_sheet_id(self) -> int:
        if self._sheet_id is None:
            metadata = await self._sheets.get_metadata(self._sid)
            for sheet in metadata.get("sheets", []):
                props = sheet.get("properties", {})
                if props.get("title") == self._tab.name:
                    self._sheet_id = int(props["sheetId"])
                    break
            else:
                raise SpreadsheetNeedsRepair(
                    f"The '{self._tab.name}' sheet is missing. Repair the spreadsheet.",
                    details={"tab": self._tab.name},
                )
        return self._sheet_id

    async def _append(
        self, tab: TabSchema, header: Header, rows: _list[Cells], *, after_row: int | None
    ) -> None:
        """Write rows just below `after_row` (the last used row), from column A.

        Not Google's `values:append`: it guesses where the table is and can guess
        wrong (with hidden columns it once started rows at column B, D-045). A
        fixed range is also idempotent, so a lost response is simply retried.
        `after_row=None` finds the last used row from column A (the audit log,
        whose rows are never read whole here).
        """
        if after_row is None:
            used = await self._sheets.get_values(self._sid, f"{codec.quote_tab(tab.name)}!A:A")
            after_row = max(len(used), 1)
        first, last = after_row + 1, after_row + len(rows)
        width = len(header)
        target = f"{codec.quote_tab(tab.name)}!A{first}:{codec.column_letter(width - 1)}{last}"
        values = [[cells.get(h, "") for h in header] for cells in rows]
        try:
            await self._sheets.update(self._sid, target, values)
        except GoogleApiError as exc:
            if "exceeds grid limits" not in exc.message:
                raise
            await self._grow(tab, last)
            await self._sheets.update(self._sid, target, values)

    async def _grow(self, tab: TabSchema, rows_needed: int) -> None:
        """Add rows to the bottom of a full tab (Google's grid has a fixed size)."""
        metadata = await self._sheets.get_metadata(self._sid)
        for sheet in metadata.get("sheets", []):
            props = sheet.get("properties", {})
            if props.get("title") == tab.name:
                have = int(props.get("gridProperties", {}).get("rowCount", 0))
                more = max(rows_needed - have, 0) + GROW_ROWS
                await self._sheets.batch_update(
                    self._sid,
                    [
                        {
                            "appendDimension": {
                                "sheetId": int(props["sheetId"]),
                                "dimension": "ROWS",
                                "length": more,
                            }
                        }
                    ],
                )
                return
        raise SpreadsheetNeedsRepair(
            f"The '{tab.name}' sheet is missing. Repair the spreadsheet.",
            details={"tab": tab.name},
        )

    async def _audit(self, record: BaseRecord, action: str, changes: dict[str, Any]) -> None:
        """Best effort by design: the record is already written, and failing the
        caller now would invite a duplicate retry. A failed audit write is logged
        in full so the trail survives in the logs (decisions.md D-016)."""
        if not self._audited:
            return
        event = AuditEvent(
            organization_id=record.organization_id,
            actor=self._actor,
            action=action,
            entity=self._tab.name,
            entity_id=str(record.id),
            entity_version=record.version,
            changes=changes,
        )
        try:
            if self._audit_header is None:
                rows = await self._sheets.get_values(
                    self._sid, f"{codec.tab_range(AUDIT_TAB.name)}!1:1"
                )
                self._audit_header = codec.header_keys(rows[0]) if rows else list(AUDIT_TAB.columns)
            cells = codec.encode(AUDIT_TAB, event)
            await self._append(AUDIT_TAB, self._audit_header, [cells], after_row=None)
        except Exception:
            logger.exception(
                "audit write failed", extra={"audit_event": event.model_dump(mode="json")}
            )


def _diff(before: BaseRecord, after: BaseRecord) -> dict[str, list[str]]:
    skip = {"version", "updated_at", "created_at"}
    # Personal data (D-048) is logged as changed, without its values.
    private: frozenset[str] = getattr(type(after), "PRIVATE_FIELDS", frozenset())
    return {
        name: (
            ["(private)", "(private)"]
            if name in private
            else [codec.to_cell(getattr(before, name)), codec.to_cell(getattr(after, name))]
        )
        for name in type(after).model_fields
        if name not in skip and getattr(before, name) != getattr(after, name)
    }
