"""Spreadsheet backups (plan §11, backup and recovery; decisions.md D-036).

A backup is a Drive copy of the organisation's spreadsheet, in its Datadensity office
folder in the owner's Drive. Copies are made under the organisation's write
lock, so a backup never holds half of a change. Automatic backups run weekly
(the newest 8 are kept; older ones go to the Drive bin); manual ones are kept
until someone deletes them in Drive.

Restore makes a fresh copy of a backup the live spreadsheet. The current one
is backed up first, then renamed "(replaced …)" and left in place: nothing is
deleted. Accounting sync is paused, since records sent after the backup was
made would otherwise be sent again.
"""

import contextlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.db.base import utc_now
from app.db.models import (
    AccountingConnection,
    BackupKind,
    Organization,
    SpreadsheetBackup,
)
from app.integrations.google_api import GoogleApiError, GoogleNotFound, GoogleTransientError
from app.integrations.google_drive import DriveClient, DriveFile
from app.services.spreadsheet_service import GoogleWorkspace, SpreadsheetService, SpreadsheetStatus
from app.storage.locks import WriteLock
from app.storage.schema import SPREADSHEET_TITLE

logger = logging.getLogger(__name__)

BACKUP_PROPERTY = "ledgerpilot_backup_id"
RESTORE_PROPERTY = "ledgerpilot_restore_id"
AUTOMATIC_EVERY = timedelta(days=7)
KEEP_AUTOMATIC = 8


def export_url(file_id: str) -> str:
    """Download link for an .xlsx copy (kept outside Google, e.g. offline)."""
    return f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=xlsx"


async def last_automatic_backup(db: AsyncSession, organization_id: uuid.UUID) -> datetime | None:
    return await db.scalar(
        select(SpreadsheetBackup.created_at)
        .where(
            SpreadsheetBackup.organization_id == organization_id,
            SpreadsheetBackup.kind == BackupKind.AUTOMATIC,
        )
        .order_by(SpreadsheetBackup.created_at.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class Restored:
    status: SpreadsheetStatus
    previous_backup: SpreadsheetBackup
    accounting_paused: bool


class BackupService:
    def __init__(
        self,
        db: AsyncSession,
        workspace: GoogleWorkspace,
        spreadsheets: SpreadsheetService,
        write_lock: WriteLock,
    ) -> None:
        self._db = db
        self._workspace = workspace
        self._spreadsheets = spreadsheets
        self._lock = write_lock

    # --- Reads ------------------------------------------------------------------------

    async def list(self, org: Organization) -> list[SpreadsheetBackup]:
        rows = await self._db.scalars(
            select(SpreadsheetBackup)
            .where(
                SpreadsheetBackup.organization_id == org.id,
                SpreadsheetBackup.removed_at.is_(None),
            )
            .order_by(SpreadsheetBackup.created_at.desc())
        )
        return list(rows)

    async def last_automatic(self, organization_id: uuid.UUID) -> datetime | None:
        return await last_automatic_backup(self._db, organization_id)

    # --- Backup -----------------------------------------------------------------------

    async def create(
        self, org: Organization, kind: BackupKind, *, user_id: uuid.UUID | None = None
    ) -> SpreadsheetBackup:
        self._require_spreadsheet(org)
        async with self._lock(org.id):
            backup = await self._copy(org, kind, user_id=user_id)
        if kind == BackupKind.AUTOMATIC:
            await self._prune(org)
        return backup

    async def _copy(
        self, org: Organization, kind: BackupKind, *, user_id: uuid.UUID | None, note: str = ""
    ) -> SpreadsheetBackup:
        """Copy the live spreadsheet. The caller holds the write lock."""
        backup_id = uuid.uuid4()
        now = utc_now()
        name = f"Datadensity office backup — {org.name} — {now:%Y-%m-%d %H:%M} UTC{note}"
        file = await self._copy_file(
            org.spreadsheet_id,  # type: ignore[arg-type]
            name,
            org,
            BACKUP_PROPERTY,
            str(backup_id),
        )
        backup = SpreadsheetBackup(
            id=backup_id,
            organization_id=org.id,
            file_id=file.id,
            name=name,
            url=file.web_view_link,
            kind=kind,
            created_by_user_id=user_id,
            created_at=now,
        )
        self._db.add(backup)
        await self._db.commit()
        logger.info(
            "spreadsheet backed up", extra={"organization_id": str(org.id), "kind": kind.value}
        )
        return backup

    async def _copy_file(
        self, source_id: str, name: str, org: Organization, prop: str, value: str
    ) -> DriveFile:
        drive = self._drive(org)
        try:
            return await drive.copy(
                source_id,
                name,
                parent_id=org.drive_folder_id,
                app_properties={prop: value},  # type: ignore[arg-type]
            )
        except GoogleTransientError:
            # The copy may have happened even though the answer was lost.
            found = await drive.find_by_property(prop, value)
            if found is None:
                raise
            return found

    async def _prune(self, org: Organization) -> int:
        automatic = [b for b in await self.list(org) if b.kind == BackupKind.AUTOMATIC]
        drive = self._drive(org)
        removed = 0
        for old in automatic[KEEP_AUTOMATIC:]:
            with contextlib.suppress(GoogleNotFound):
                await drive.trash(old.file_id)
            old.removed_at = utc_now()
            removed += 1
        if removed:
            await self._db.commit()
        return removed

    # --- Restore ----------------------------------------------------------------------

    async def restore(
        self, org: Organization, backup_id: uuid.UUID, *, user_id: uuid.UUID
    ) -> Restored:
        self._require_spreadsheet(org)
        backup = await self._db.get(SpreadsheetBackup, backup_id)
        if backup is None or backup.organization_id != org.id or backup.removed_at:
            raise NotFoundError("Backup not found")
        drive = self._drive(org)
        try:
            source = await drive.get(backup.file_id)
        except GoogleNotFound:
            source = None
        if source is None or source.trashed:
            raise ConflictError("This backup is no longer in Drive (it was deleted or binned).")

        async with self._lock(org.id):
            previous = await self._copy(
                org, BackupKind.MANUAL, user_id=user_id, note=" — before restore"
            )
            restored = await self._copy_file(
                backup.file_id, SPREADSHEET_TITLE, org, RESTORE_PROPERTY, str(uuid.uuid4())
            )
            replaced = org.spreadsheet_id
            org.spreadsheet_id = restored.id
            org.spreadsheet_url = restored.web_view_link
            await self._db.commit()
            with contextlib.suppress(GoogleApiError):  # only a name; the switch is done
                await drive.rename(
                    replaced,  # type: ignore[arg-type]
                    f"{SPREADSHEET_TITLE} (replaced {utc_now():%Y-%m-%d %H:%M} UTC)",
                )
            paused = await self._pause_accounting(org.id)
        logger.warning(
            "spreadsheet restored from a backup",
            extra={"organization_id": str(org.id), "backup_id": str(backup_id)},
        )
        # Backups made before a schema change get the new tabs and columns.
        status = await self._spreadsheets.provision(org)
        return Restored(status=status, previous_backup=previous, accounting_paused=paused)

    async def _pause_accounting(self, organization_id: uuid.UUID) -> bool:
        conn = await self._db.scalar(
            select(AccountingConnection).where(
                AccountingConnection.organization_id == organization_id
            )
        )
        if conn is None:
            return False
        settings = json.loads(conn.settings or "{}")  # stored as JSON text
        if not settings.get("enabled"):
            return False
        conn.settings = json.dumps({**settings, "enabled": False}, sort_keys=True)
        await self._db.commit()
        return True

    # --- Helpers ----------------------------------------------------------------------

    def _drive(self, org: Organization) -> DriveClient:
        return self._workspace.drive(org.owner_user_id)

    @staticmethod
    def _require_spreadsheet(org: Organization) -> None:
        if not org.spreadsheet_id or not org.drive_folder_id:
            raise ConflictError("Create the finance spreadsheet first.")
