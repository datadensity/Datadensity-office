"""Creating and repairing an organisation's spreadsheet (plan §3.1).

There is one code path: creating a spreadsheet is "make an empty file, then
repair it". Repair compares the live spreadsheet with `schema.py` and adds only
what is missing (tabs, header columns, formatting, protection, metadata). It
never deletes or moves user data, so it is safe to run any number of times.

`plan_repair` is pure (no I/O) so the rules are easy to test; `SheetsProvisioner`
does the Google calls around it.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.integrations.google_api import GoogleNotFound, GooglePermissionDenied
from app.integrations.google_drive import DriveClient, DriveFile
from app.storage import codec
from app.storage.schema import (
    ALL_TABS,
    FOLDER_NAME_PREFIX,
    META_TAB,
    PROTECTION_DESCRIPTION,
    RETIRED_TABS,
    SCHEMA_VERSION,
    SPREADSHEET_TITLE,
    STYLE_VERSION,
    TabSchema,
    column_label,
)
from app.storage.sheets_client import Rows, SheetsClient

DEFAULT_ROWS = 1000
MIN_COLUMNS = 26
DEFAULT_SHEET_TITLES = {"Sheet1", "Sheet 1"}


def _rgb(hex_colour: str) -> dict[str, float]:
    h = hex_colour.lstrip("#")
    return {k: int(h[i : i + 2], 16) / 255 for k, i in (("red", 0), ("green", 2), ("blue", 4))}


# Light and quiet (D-045): a soft peach header, white and near-white bands.
HEADER_BG = _rgb("#fce8d6")
TEXT = _rgb("#000000")
BAND_FIRST = _rgb("#ffffff")
BAND_SECOND = _rgb("#fbf8f5")
TAB_COLOR = _rgb("#f6b26b")
HIDDEN_TAB_COLOR = _rgb("#cccccc")
COLUMN_WIDTH = 140
WIDE_COLUMNS = {"notes", "description", "billing_address", "address", "file_name"}
WIDE_WIDTH = 260


@dataclass
class RepairPlan:
    """What is wrong, and the Google requests that fix it."""

    requests: list[dict[str, Any]] = field(default_factory=list)
    values: list[tuple[str, Rows]] = field(default_factory=list)
    # Problems a user should know about (shown as "needs repair").
    issues: list[str] = field(default_factory=list)
    # Problems repair must not touch; a human has to decide.
    blocking: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SheetInfo:
    sheet_id: int
    title: str
    hidden: bool
    row_count: int
    column_count: int
    frozen_rows: int
    protected: bool
    banding_id: int | None

    @classmethod
    def from_api(cls, sheet: dict[str, Any]) -> "SheetInfo":
        props = sheet.get("properties", {})
        grid = props.get("gridProperties", {})
        bands = sheet.get("bandedRanges") or []
        return cls(
            sheet_id=int(props.get("sheetId", 0)),
            title=props.get("title", ""),
            hidden=bool(props.get("hidden", False)),
            row_count=int(grid.get("rowCount", 0)),
            column_count=int(grid.get("columnCount", 0)),
            frozen_rows=int(grid.get("frozenRowCount", 0)),
            protected=any(
                p.get("description") == PROTECTION_DESCRIPTION
                for p in sheet.get("protectedRanges", [])
            ),
            banding_id=int(bands[0]["bandedRangeId"]) if bands else None,
        )


def sheets_by_title(metadata: dict[str, Any]) -> dict[str, SheetInfo]:
    return {s.title: s for s in map(SheetInfo.from_api, metadata.get("sheets", []))}


def meta_rows(organization_id: str, provisioned_at: str) -> Rows:
    return [
        ["key", "value"],
        ["app", "Datadensity office"],
        ["schema_version", str(SCHEMA_VERSION)],
        ["organization_id", organization_id],
        ["provisioned_at", provisioned_at],
        ["repaired_at", datetime.now(UTC).isoformat()],
        ["style_version", str(STYLE_VERSION)],
    ]


def plan_repair(
    metadata: dict[str, Any],
    headers: dict[str, list[str]],
    meta_values: Rows,
    organization_id: str,
    *,
    fresh: bool = False,
    retired_with_data: frozenset[str] = frozenset(),
) -> RepairPlan:
    """`headers` are the first rows of the tabs as they are (labels or keys).
    `retired_with_data` names retired tabs that still hold rows."""
    plan = RepairPlan()
    sheets = sheets_by_title(metadata)
    used_ids = {s.sheet_id for s in sheets.values()}

    meta = {row[0]: row[1] for row in meta_values[1:] if len(row) >= 2}
    if meta.get("organization_id") and meta["organization_id"] != organization_id:
        plan.blocking.append("This spreadsheet belongs to a different organisation.")
    version = meta.get("schema_version", "")
    if version.isdigit() and int(version) > SCHEMA_VERSION:
        plan.blocking.append(
            "This spreadsheet was set up by a newer version of Datadensity office."
        )
    if plan.blocking:
        return plan

    restyle = fresh or meta.get("style_version") != str(STYLE_VERSION)
    styles: list[dict[str, Any]] = []
    for index, tab in enumerate(ALL_TABS):
        existing = sheets.get(tab.name)
        if existing is None:
            sheet_id = tab.sheet_id if tab.sheet_id not in used_ids else max(used_ids) + 1
            used_ids.add(sheet_id)
            if not fresh and not tab.is_hidden:
                plan.issues.append(f"Missing worksheet '{tab.name}'.")
            plan.requests.append(_add_sheet(tab, sheet_id))
            plan.values.append(_header_values(tab, [], list(tab.columns)))
            plan.requests.append(_protect(sheet_id))
            styles += _style(tab, sheet_id, index, list(tab.columns), banding_id=None)
            continue

        raw = headers.get(tab.name, [])
        header = codec.header_keys(raw)
        duplicates = sorted({h for h in header if h and header.count(h) > 1})
        if duplicates:
            plan.blocking.append(
                f"'{tab.name}' has duplicate column names: {', '.join(duplicates)}."
            )
            continue

        missing = [c for c in tab.columns if c not in header]
        if missing:
            if header and not tab.is_hidden:
                plan.issues.append(f"'{tab.name}' is missing columns: {', '.join(missing)}.")
            elif not header and not tab.is_hidden:
                plan.issues.append(f"'{tab.name}' has no header row.")
            needed = len(header) + len(missing)
            if existing.column_count < needed:
                plan.requests.append(_set_columns(existing.sheet_id, needed))
        final = header + missing
        if missing or raw != _labels(final, raw):
            plan.values.append(_header_values(tab, raw, final))
        if not existing.protected:
            plan.requests.append(_protect(existing.sheet_id))
        if restyle or missing or existing.frozen_rows != 1 or existing.hidden != tab.is_hidden:
            styles += _style(tab, existing.sheet_id, index, final, banding_id=existing.banding_id)

    for title in RETIRED_TABS:
        if (retired := sheets.get(title)) is None:
            continue
        if title in retired_with_data:
            if not retired.hidden:
                styles.append(_sheet_properties(retired.sheet_id, hidden=True))
        else:
            plan.requests.append({"deleteSheet": {"sheetId": retired.sheet_id}})

    if fresh:
        for title, sheet in sheets.items():
            if title in DEFAULT_SHEET_TITLES:
                plan.requests.append({"deleteSheet": {"sheetId": sheet.sheet_id}})

    plan.requests += styles
    plan.values.append(
        (
            f"{codec.quote_tab(META_TAB.name)}!A1:B7",
            meta_rows(organization_id, meta.get("provisioned_at") or datetime.now(UTC).isoformat()),
        )
    )
    return plan


def _labels(keys: list[str], raw: list[str]) -> list[str]:
    """The header as it should read: labels for known columns, anything a
    person added kept as typed."""
    known = {c for t in ALL_TABS for c in t.columns}
    out = []
    for i, key in enumerate(keys):
        typed = raw[i] if i < len(raw) else ""
        out.append(column_label(key) if key in known else typed)
    return out


def _header_values(tab: TabSchema, raw: list[str], keys: list[str]) -> tuple[str, Rows]:
    row = list(keys) if tab.name == META_TAB.name else _labels(keys, raw)
    return _header_range(tab.name, 0, len(row)), [row]


def _header_range(tab_name: str, start: int, width: int) -> str:
    end = codec.column_letter(start + width - 1)
    return f"{codec.quote_tab(tab_name)}!{codec.column_letter(start)}1:{end}1"


def _add_sheet(tab: TabSchema, sheet_id: int) -> dict[str, Any]:
    return {
        "addSheet": {
            "properties": {
                "sheetId": sheet_id,
                "title": tab.name,
                "hidden": tab.is_hidden,
                "gridProperties": {
                    "rowCount": DEFAULT_ROWS,
                    "columnCount": max(MIN_COLUMNS, len(tab.columns)),
                    "frozenRowCount": 1,
                },
            }
        }
    }


def _set_columns(sheet_id: int, count: int) -> dict[str, Any]:
    return {
        "updateSheetProperties": {
            "properties": {"sheetId": sheet_id, "gridProperties": {"columnCount": count}},
            "fields": "gridProperties.columnCount",
        }
    }


def _protect(sheet_id: int) -> dict[str, Any]:
    # warningOnly: the owner can still edit (it's their spreadsheet) but is
    # warned first. Manual edits are then caught by row_hash.
    return {
        "addProtectedRange": {
            "protectedRange": {
                "range": {"sheetId": sheet_id},
                "description": PROTECTION_DESCRIPTION,
                "warningOnly": True,
            }
        }
    }


def _sheet_properties(sheet_id: int, *, hidden: bool, index: int | None = None) -> dict[str, Any]:
    props: dict[str, Any] = {
        "sheetId": sheet_id,
        "hidden": hidden,
        "tabColorStyle": {"rgbColor": HIDDEN_TAB_COLOR if hidden else TAB_COLOR},
        "gridProperties": {"frozenRowCount": 1},
    }
    fields = "hidden,tabColorStyle,gridProperties.frozenRowCount"
    if index is not None:
        props["index"] = index
        fields += ",index"
    return {"updateSheetProperties": {"properties": props, "fields": fields}}


def _style(
    tab: TabSchema, sheet_id: int, index: int, header: list[str], *, banding_id: int | None
) -> list[dict[str, Any]]:
    """Order, visibility, light header and bands, and which columns show."""
    requests = [
        _sheet_properties(sheet_id, hidden=tab.is_hidden, index=index),
        {  # black text on every cell (older sheets had white header text)
            "repeatCell": {
                "range": {"sheetId": sheet_id},
                "cell": {"userEnteredFormat": {"textFormat": {"foregroundColor": TEXT}}},
                "fields": "userEnteredFormat.textFormat.foregroundColor",
            }
        },
        {
            "repeatCell": {
                "range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": 1},
                "cell": {
                    "userEnteredFormat": {
                        "backgroundColor": HEADER_BG,
                        "textFormat": {"foregroundColor": TEXT, "bold": True},
                        "verticalAlignment": "MIDDLE",
                    }
                },
                "fields": "userEnteredFormat(backgroundColor,textFormat,verticalAlignment)",
            }
        },
    ]
    if tab.is_hidden:
        return requests
    bands = {
        "range": {
            "sheetId": sheet_id,
            "startRowIndex": 0,
            "startColumnIndex": 0,
            "endColumnIndex": len(header),
        },
        "rowProperties": {
            "headerColor": HEADER_BG,
            "firstBandColor": BAND_FIRST,
            "secondBandColor": BAND_SECOND,
        },
    }
    if banding_id is None:
        requests.append({"addBanding": {"bandedRange": bands}})
    else:
        requests.append(
            {
                "updateBanding": {
                    "bandedRange": {"bandedRangeId": banding_id, **bands},
                    "fields": "range,rowProperties",
                }
            }
        )
    shown = set(tab.shown)
    for column, key in enumerate(header):
        visible = key in shown
        properties: dict[str, Any] = {"hiddenByUser": not visible}
        fields = "hiddenByUser"
        if visible:
            properties["pixelSize"] = WIDE_WIDTH if key in WIDE_COLUMNS else COLUMN_WIDTH
            fields += ",pixelSize"
        requests.append(
            {
                "updateDimensionProperties": {
                    "range": {
                        "sheetId": sheet_id,
                        "dimension": "COLUMNS",
                        "startIndex": column,
                        "endIndex": column + 1,
                    },
                    "properties": properties,
                    "fields": fields,
                }
            }
        )
    return requests


@dataclass(frozen=True)
class SpreadsheetFile:
    spreadsheet_id: str
    spreadsheet_url: str | None
    folder_id: str


class SheetsProvisioner:
    def __init__(self, sheets: SheetsClient, drive: DriveClient) -> None:
        self._sheets = sheets
        self._drive = drive

    async def find_file(self, file_id: str | None) -> DriveFile | None:
        """The file if it still exists and is not in the bin."""
        if not file_id:
            return None
        try:
            file = await self._drive.get(file_id)
        except (GoogleNotFound, GooglePermissionDenied):
            return None
        return None if file.trashed else file

    async def ensure_folder(self, folder_id: str | None, organization_name: str) -> str:
        if await self.find_file(folder_id):
            return folder_id  # type: ignore[return-value]
        folder = await self._drive.create_folder(f"{FOLDER_NAME_PREFIX} — {organization_name}")
        return folder.id

    async def create_spreadsheet(self, folder_id: str) -> DriveFile:
        return await self._drive.create_spreadsheet(SPREADSHEET_TITLE, folder_id)

    async def inspect(
        self, spreadsheet_id: str, organization_id: str, *, fresh: bool = False
    ) -> RepairPlan:
        metadata = await self._sheets.get_metadata(spreadsheet_id)
        present = sheets_by_title(metadata)
        tabs = [t for t in ALL_TABS if t.name in present]
        ranges = [f"{codec.quote_tab(t.name)}!1:1" for t in tabs]
        retired = [t for t in RETIRED_TABS if t in present]
        ranges += [f"{codec.quote_tab(t)}!A2:Z" for t in retired]
        has_meta = META_TAB.name in present
        if has_meta:
            ranges.append(f"{codec.quote_tab(META_TAB.name)}!A1:B20")
        results = await self._sheets.batch_get(spreadsheet_id, ranges) if ranges else []
        headers = {
            t.name: (rows[0] if rows else []) for t, rows in zip(tabs, results, strict=False)
        }
        retired_rows = results[len(tabs) : len(tabs) + len(retired)]
        with_data = frozenset(
            t for t, rows in zip(retired, retired_rows, strict=True) if any(any(r) for r in rows)
        )
        meta_values = results[-1] if has_meta and results else []
        return plan_repair(
            metadata,
            headers,
            meta_values,
            organization_id,
            fresh=fresh,
            retired_with_data=with_data,
        )

    async def repair(
        self, spreadsheet_id: str, organization_id: str, *, fresh: bool = False
    ) -> RepairPlan:
        """Applies fixes and returns what is still wrong afterwards."""
        plan = await self.inspect(spreadsheet_id, organization_id, fresh=fresh)
        if plan.blocking:
            return plan
        # Structure first (tabs must exist before values are written to them).
        await self._sheets.batch_update(spreadsheet_id, plan.requests)
        await self._sheets.batch_update_values(spreadsheet_id, plan.values)
        return await self.inspect(spreadsheet_id, organization_id)
