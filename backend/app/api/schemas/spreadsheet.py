from pydantic import BaseModel

from app.services.spreadsheet_service import SpreadsheetState, SpreadsheetStatus
from app.storage.integrity import TabReport


class SpreadsheetStatusOut(BaseModel):
    state: SpreadsheetState
    spreadsheet_url: str | None
    folder_url: str | None
    issues: list[str]
    blocking: list[str]

    @classmethod
    def of(cls, s: SpreadsheetStatus) -> "SpreadsheetStatusOut":
        return cls(
            state=s.state,
            spreadsheet_url=s.spreadsheet_url,
            folder_url=s.folder_url,
            issues=s.issues,
            blocking=s.blocking,
        )


class RowIssueOut(BaseModel):
    row: int
    record_id: str | None
    problem: str


class TabReportOut(BaseModel):
    tab: str
    rows: int
    issues: list[RowIssueOut]
    truncated: bool

    @classmethod
    def of(cls, r: TabReport) -> "TabReportOut":
        return cls(
            tab=r.tab,
            rows=r.rows,
            issues=[
                RowIssueOut(row=i.row, record_id=i.record_id, problem=i.problem) for i in r.issues
            ],
            truncated=r.truncated,
        )


class IntegrityReportOut(BaseModel):
    ok: bool
    tabs: list[TabReportOut]
