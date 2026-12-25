"""Keeps an organisation's Drive folder arranged (D-044).

A reconcile pass, safe to repeat: it reads the books, works out where every
file belongs (`app/finance/drive_layout.py`) and makes Drive match: creates
missing folders, renames party folders, moves files, and saves or refreshes
invoice PDFs. Files someone moved out of Datadensity office's folders are left where
they are.

Folders and PDFs are tagged with app properties (organisation + key), so a
lost response never makes a duplicate: the next pass finds the tagged file.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Organization, SpreadsheetBackup
from app.finance.drive_layout import BACKUPS, Books, Folder, InvoiceFile, plan
from app.finance.invoice_document import build_invoice_document
from app.integrations.google_api import GoogleTransientError
from app.integrations.google_drive import DriveClient, DriveFile
from app.services.finance.invoice_pdf import render_invoice_pdf
from app.services.finance.invoices import InvoiceService
from app.services.maintenance.party_names import refresh_party_names
from app.services.organization_service import invoice_profile
from app.services.spreadsheet_service import GoogleWorkspace, SpreadsheetService
from app.storage.schema import SPREADSHEET_TITLE

logger = logging.getLogger(__name__)

ACTOR = "system:drive-folders"
ORG_PROPERTY = "ledgerpilot_org"
FOLDER_PROPERTY = "ledgerpilot_folder"
INVOICE_PROPERTY = "ledgerpilot_invoice_id"
PDF_VERSION_PROPERTY = "ledgerpilot_pdf_version"
PDF_MIME = "application/pdf"


@dataclass
class Arranged:
    folders_created: int = 0
    folders_renamed: int = 0
    files_moved: int = 0
    pdfs_saved: int = 0


class DriveFolders:
    def __init__(
        self, db: AsyncSession, workspace: GoogleWorkspace, spreadsheets: SpreadsheetService
    ) -> None:
        self._db = db
        self._workspace = workspace
        self._spreadsheets = spreadsheets

    async def arrange(self, org: Organization) -> Arranged:
        if not org.drive_folder_id or not org.spreadsheet_id:
            return Arranged()
        root = org.drive_folder_id
        ctx = self._spreadsheets.organization_context(org, is_manager=True, actor=ACTOR)
        books = Books(
            documents=await ctx.documents.list(org.id),
            invoices=await ctx.invoices.list(org.id),
            expenses=await ctx.expenses.list(org.id),
            customers=await ctx.customers.list(org.id),
            vendors=await ctx.vendors.list(org.id),
        )
        await refresh_party_names(ctx, books)  # same reads, so done here
        layout = plan(books)
        drive = self._workspace.drive(org.owner_user_id)
        files = await drive.list_all()
        mine = [f for f in files if f.app_properties.get(ORG_PROPERTY) == str(org.id)]
        done = Arranged()

        ids = await self._folders(drive, org, root, layout.folders, mine, done)
        ours = {root, *ids.values()}
        by_id = {f.id: f for f in files}

        wanted: dict[str, str] = {
            file_id: ids[folder.key] for file_id, folder in layout.documents.items()
        }
        for backup_id in await self._backup_files(org):
            wanted[backup_id] = ids[BACKUPS.key]
        replaced = f"{SPREADSHEET_TITLE} (replaced"
        for f in files:
            if f.name.startswith(replaced) and root in f.parents:
                wanted[f.id] = ids[BACKUPS.key]
        wanted.pop(org.spreadsheet_id, None)  # the live sheet stays at the top

        for file_id, target in wanted.items():
            f = by_id.get(file_id)
            if f is not None and await _place(drive, f, target, ours):
                done.files_moved += 1

        pdfs = {
            f.app_properties[INVOICE_PROPERTY]: f
            for f in mine
            if INVOICE_PROPERTY in f.app_properties
        }
        invoices = InvoiceService(ctx)
        for item in layout.invoices:
            target = ids[item.folder.key]
            existing = pdfs.get(str(item.invoice.id))
            if await self._save_pdf(drive, org, invoices, item, existing, target, ours):
                done.pdfs_saved += 1

        if done != Arranged():
            logger.info(
                "drive folder arranged",
                extra={"organization_id": str(org.id), **done.__dict__},
            )
        return done

    async def _folders(
        self,
        drive: DriveClient,
        org: Organization,
        root: str,
        folders: list[Folder],
        mine: list[DriveFile],
        done: Arranged,
    ) -> dict[str, str]:
        found = {
            f.app_properties[FOLDER_PROPERTY]: f
            for f in mine
            if FOLDER_PROPERTY in f.app_properties
        }
        ids: dict[str, str] = {}
        for folder in folders:  # parents come first
            parent = root if folder.parent is None else ids[folder.parent]
            existing = found.get(folder.key)
            if existing is None:
                created = await drive.create_folder(
                    folder.name,
                    parent_id=parent,
                    app_properties={ORG_PROPERTY: str(org.id), FOLDER_PROPERTY: folder.key},
                )
                ids[folder.key] = created.id
                done.folders_created += 1
                continue
            ids[folder.key] = existing.id
            if existing.name != folder.name:
                await drive.rename(existing.id, folder.name)
                done.folders_renamed += 1
            if existing.parents != (parent,):
                await drive.move(existing.id, to=parent, away_from=existing.parents)
        return ids

    async def _backup_files(self, org: Organization) -> list[str]:
        rows = await self._db.scalars(
            select(SpreadsheetBackup.file_id).where(
                SpreadsheetBackup.organization_id == org.id,
                SpreadsheetBackup.removed_at.is_(None),
            )
        )
        return list(rows)

    async def _save_pdf(
        self,
        drive: DriveClient,
        org: Organization,
        invoices: InvoiceService,
        item: InvoiceFile,
        existing: DriveFile | None,
        target: str,
        ours: set[str],
    ) -> bool:
        """Save the invoice's PDF, or refresh it when the invoice, its customer
        or the organisation's invoice details changed since."""
        version = f"{item.invoice.version}.{item.customer.version}.{org.version}"
        if existing is not None and existing.app_properties.get(PDF_VERSION_PROPERTY) == version:
            await _place(drive, existing, target, ours)
            return False
        view = await invoices.get(item.invoice.id)
        document = build_invoice_document(
            organization_name=org.name,
            profile=invoice_profile(org),
            invoice=view.invoice,
            # The stored status, not "overdue": the file shouldn't change by itself.
            status=view.invoice.status,
            customer=view.customer,
            lines=view.lines or [],
        )
        content = render_invoice_pdf(document)
        properties = {
            ORG_PROPERTY: str(org.id),
            INVOICE_PROPERTY: str(item.invoice.id),
            PDF_VERSION_PROPERTY: version,
        }
        if existing is not None:
            await drive.replace_content(
                existing.id, PDF_MIME, content, name=document.file_name, app_properties=properties
            )
            await _place(drive, existing, target, ours)
            return True
        try:
            await drive.upload(
                document.file_name, PDF_MIME, content, parent_id=target, app_properties=properties
            )
        except GoogleTransientError:
            # It may have arrived; the next pass finds it by its tag either way.
            if await drive.find_by_property(INVOICE_PROPERTY, str(item.invoice.id)) is None:
                raise
        return True


async def _place(drive: DriveClient, f: DriveFile, target: str, ours: set[str]) -> bool:
    """Move `f` into `target` unless it's there, or someone filed it elsewhere."""
    if f.parents == (target,):
        return False
    if not set(f.parents) <= ours:
        return False  # moved out of Datadensity office's folders by a person: leave it
    await drive.move(f.id, to=target, away_from=tuple(p for p in f.parents if p != target))
    return True
