"""Spreadsheet integrity check (plan §3.6 "periodic integrity checks").

Model-agnostic: it validates what every row must have (a UUID, this
organisation's id, an integer version, an intact row hash, a unique id) without
knowing the entity's other fields. Read-only; it reports, never fixes.
"""

import uuid
from dataclasses import dataclass, field

from app.storage import codec
from app.storage.schema import ROW_HASH, TABS
from app.storage.sheets_client import SheetsClient

MAX_ISSUES_PER_TAB = 50


@dataclass(frozen=True)
class RowIssue:
    row: int
    record_id: str | None
    problem: str


@dataclass
class TabReport:
    tab: str
    rows: int = 0
    issues: list[RowIssue] = field(default_factory=list)
    truncated: bool = False

    def add(self, issue: RowIssue) -> None:
        if len(self.issues) < MAX_ISSUES_PER_TAB:
            self.issues.append(issue)
        else:
            self.truncated = True


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


async def check_integrity(
    sheets: SheetsClient, spreadsheet_id: str, organization_id: uuid.UUID
) -> list[TabReport]:
    tables = await sheets.batch_get(spreadsheet_id, [codec.tab_range(t.name) for t in TABS])
    org = str(organization_id)
    reports = []
    for tab, values in zip(TABS, tables, strict=True):
        report = TabReport(tab.name)
        reports.append(report)
        header = codec.header_keys(values[0]) if values else []
        missing = [c for c in tab.columns if c not in header]
        if missing:
            report.add(RowIssue(1, None, f"Missing columns: {', '.join(missing)}"))
            continue

        first_row: dict[str, int] = {}
        for number, raw in enumerate(values[1:], start=2):
            if not any(raw):
                continue
            report.rows += 1
            cells = dict(zip(header, raw + [""] * (len(header) - len(raw)), strict=False))
            rid = cells.get("id") or None

            if not rid or not _is_uuid(rid):
                report.add(RowIssue(number, rid, "Missing or invalid id"))
            elif rid in first_row:
                report.add(RowIssue(number, rid, f"Duplicate id (also on row {first_row[rid]})"))
            else:
                first_row[rid] = number

            if cells.get("organization_id") != org:
                report.add(RowIssue(number, rid, "Belongs to a different organisation"))
            if not cells.get("version", "").isdigit():
                report.add(RowIssue(number, rid, "Invalid version"))
            if not cells.get(ROW_HASH):
                report.add(RowIssue(number, rid, "Added by hand (no row hash)"))
            elif codec.is_manually_edited(tab, cells):
                report.add(RowIssue(number, rid, "Edited outside Datadensity office"))
    return reports
