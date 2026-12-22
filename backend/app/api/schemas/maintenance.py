import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.db.models import IntegrityReport, Job, SpreadsheetBackup
from app.services.maintenance.backups import export_url
from app.services.maintenance.monitor import JobSummary, label


class JobSummaryOut(BaseModel):
    status: Literal["ok", "behind"]
    waiting: int
    running: int
    failed_recently: int
    oldest_waiting_seconds: int | None

    @classmethod
    def of(cls, s: JobSummary) -> "JobSummaryOut":
        return cls(
            status="behind" if s.behind else "ok",
            waiting=s.waiting,
            running=s.running,
            failed_recently=s.failed_recently,
            oldest_waiting_seconds=s.oldest_waiting_seconds,
        )


class FailedJobOut(BaseModel):
    id: uuid.UUID
    kind: str
    label: str
    attempts: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, job: Job) -> "FailedJobOut":
        return cls(
            id=job.id,
            kind=job.kind,
            label=label(job.kind),
            attempts=job.attempts,
            error=job.last_error,
            created_at=job.created_at,
            finished_at=job.finished_at,
        )


class JobsOut(BaseModel):
    summary: JobSummaryOut
    failed: list[FailedJobOut]


class BackupOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    url: str | None
    download_url: str
    created_at: datetime

    @classmethod
    def of(cls, b: SpreadsheetBackup) -> "BackupOut":
        return cls(
            id=b.id,
            name=b.name,
            kind=b.kind,
            url=b.url,
            download_url=export_url(b.file_id),
            created_at=b.created_at,
        )


class BackupsOut(BaseModel):
    automatic: bool
    # The live spreadsheet as an .xlsx file, for a copy outside Google.
    download_url: str | None
    backups: list[BackupOut]


class RestoreOut(BaseModel):
    state: str
    spreadsheet_url: str | None
    previous_backup: BackupOut
    accounting_paused: bool


class IntegrityIssueOut(BaseModel):
    tab: str
    row: int | None
    record_id: str | None
    problem: str


class IntegrityOut(BaseModel):
    checked_at: datetime | None
    issue_count: int
    issues: list[IntegrityIssueOut]
    error: str | None

    @classmethod
    def of(cls, r: IntegrityReport | None) -> "IntegrityOut":
        if r is None:
            return cls(checked_at=None, issue_count=0, issues=[], error=None)
        return cls(
            checked_at=r.checked_at,
            issue_count=r.issue_count,
            issues=[IntegrityIssueOut.model_validate(i) for i in r.issues],
            error=r.error,
        )
