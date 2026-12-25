"""An organisation's spreadsheet: status, provisioning, integrity, repositories.

All Google calls for an organisation are made with the **owner's** Drive grant
(decisions.md D-011): the spreadsheet lives in the owner's Drive.
"""

import logging
import uuid
from dataclasses import dataclass, field
from enum import StrEnum

import httpx2 as httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.db.models import Membership, Organization, Role
from app.integrations.google_api import (
    GoogleAccessTokens,
    GoogleApi,
    GoogleNotFound,
    GooglePermissionDenied,
    RetryPolicy,
)
from app.integrations.google_drive import DriveClient
from app.models.accounting import SyncRecord
from app.models.approvals import ApprovalRequest
from app.models.banking import BankAccount, BankTransaction
from app.models.base import BaseRecord
from app.models.contacts import Customer, Vendor
from app.models.documents import Document
from app.models.employees import Employee
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.lines import ExpenseItem, InvoiceItem
from app.models.messages import Message
from app.models.payroll import PayrollRun, Payslip
from app.models.reimbursements import Reimbursement
from app.services.finance.context import FinanceContext
from app.services.google_credential_service import GoogleCredentialService
from app.services.organization_service import MANAGERS
from app.storage.idempotency import IdempotencyStore
from app.storage.integrity import TabReport, check_integrity
from app.storage.locks import WriteLock
from app.storage.schema import TAB_BY_NAME, TabSchema
from app.storage.sheets_client import SheetsClient
from app.storage.sheets_provisioner import RepairPlan, SheetsProvisioner
from app.storage.sheets_repository import SheetsRepository

logger = logging.getLogger(__name__)


class GoogleWorkspace:
    """Builds Google API clients acting as a given user. One per app."""

    def __init__(
        self, http: httpx.AsyncClient, tokens: GoogleAccessTokens, retry: RetryPolicy
    ) -> None:
        self.http = http
        self.tokens = tokens
        self.retry = retry

    def api(self, user_id: uuid.UUID) -> GoogleApi:
        return GoogleApi(self.http, self.tokens, user_id, self.retry)

    def sheets(self, user_id: uuid.UUID) -> SheetsClient:
        return SheetsClient(self.api(user_id))

    def drive(self, user_id: uuid.UUID) -> DriveClient:
        return DriveClient(self.api(user_id))


class SpreadsheetState(StrEnum):
    NOT_PROVISIONED = "not_provisioned"
    OWNER_NOT_CONNECTED = "owner_not_connected"  # owner hasn't granted Drive access
    MISSING = "missing"  # deleted or in the bin
    INACCESSIBLE = "inaccessible"  # exists, but our grant can't open it
    NEEDS_REPAIR = "needs_repair"  # fixable automatically
    CONFLICT = "conflict"  # needs a human (see blocking)
    READY = "ready"


@dataclass(frozen=True)
class SpreadsheetStatus:
    state: SpreadsheetState
    spreadsheet_url: str | None = None
    folder_url: str | None = None
    issues: list[str] = field(default_factory=list)
    blocking: list[str] = field(default_factory=list)


class SpreadsheetMissing(ConflictError):
    code = "spreadsheet_missing"


class OwnerNotConnected(ConflictError):
    code = "owner_not_connected"


def folder_url(folder_id: str | None) -> str | None:
    return f"https://drive.google.com/drive/folders/{folder_id}" if folder_id else None


class SpreadsheetService:
    def __init__(
        self,
        db: AsyncSession,
        workspace: GoogleWorkspace,
        credentials: GoogleCredentialService,
        write_lock: WriteLock,
        idempotency: IdempotencyStore,
    ) -> None:
        self._db = db
        self._workspace = workspace
        self._credentials = credentials
        self._lock = write_lock
        self._idempotency = idempotency

    def _provisioner(self, org: Organization) -> SheetsProvisioner:
        owner = org.owner_user_id
        return SheetsProvisioner(self._workspace.sheets(owner), self._workspace.drive(owner))

    def _status(
        self, org: Organization, state: SpreadsheetState, plan: RepairPlan | None = None
    ) -> SpreadsheetStatus:
        return SpreadsheetStatus(
            state=state,
            spreadsheet_url=org.spreadsheet_url,
            folder_url=folder_url(org.drive_folder_id),
            issues=plan.issues if plan else [],
            blocking=plan.blocking if plan else [],
        )

    def _state_for(self, org: Organization, plan: RepairPlan) -> SpreadsheetStatus:
        if plan.blocking:
            return self._status(org, SpreadsheetState.CONFLICT, plan)
        if plan.issues:
            return self._status(org, SpreadsheetState.NEEDS_REPAIR, plan)
        return self._status(org, SpreadsheetState.READY, plan)

    async def status(self, org: Organization) -> SpreadsheetStatus:
        # Without the owner's grant nothing can be checked or created.
        if not await self._credentials.has_drive_access(org.owner_user_id):
            return self._status(org, SpreadsheetState.OWNER_NOT_CONNECTED)
        if not org.spreadsheet_id:
            return self._status(org, SpreadsheetState.NOT_PROVISIONED)

        provisioner = self._provisioner(org)
        if await provisioner.find_file(org.spreadsheet_id) is None:
            return self._status(org, SpreadsheetState.MISSING)
        try:
            plan = await provisioner.inspect(org.spreadsheet_id, str(org.id))
        except GooglePermissionDenied:
            return self._status(org, SpreadsheetState.INACCESSIBLE)
        except GoogleNotFound:
            return self._status(org, SpreadsheetState.MISSING)
        return self._state_for(org, plan)

    async def provision(self, org: Organization) -> SpreadsheetStatus:
        """Create the spreadsheet if it is absent, otherwise repair it. Idempotent.

        Each Drive file ID is committed as soon as it exists, so a crash or
        timeout part-way never leaves an orphan that a retry would duplicate.
        """
        if not await self._credentials.has_drive_access(org.owner_user_id):
            raise OwnerNotConnected("The organisation owner needs to connect Google Drive first.")
        provisioner = self._provisioner(org)
        async with self._lock(org.id):
            folder_id = await provisioner.ensure_folder(org.drive_folder_id, org.name)
            if folder_id != org.drive_folder_id:
                org.drive_folder_id = folder_id
                await self._db.commit()

            fresh = False
            if await provisioner.find_file(org.spreadsheet_id) is None:
                file = await provisioner.create_spreadsheet(folder_id)
                org.spreadsheet_id = file.id
                org.spreadsheet_url = file.web_view_link
                await self._db.commit()
                fresh = True
                logger.info("spreadsheet created", extra={"organization_id": str(org.id)})

            plan = await provisioner.repair(org.spreadsheet_id, str(org.id), fresh=fresh)  # type: ignore[arg-type]
        return self._state_for(org, plan)

    async def upgrade(self, org: Organization) -> SpreadsheetStatus:
        """Repair the spreadsheet if it needs it and nothing blocks the repair.

        Run once per deploy by the maintenance pass (D-047), so a new schema
        (added tabs or columns, never removals: D-015) reaches every sheet
        without anyone pressing Repair. A blocked sheet is left for a person.
        """
        status = await self.status(org)
        if status.state != SpreadsheetState.NEEDS_REPAIR:
            return status
        logger.info("spreadsheet upgraded", extra={"organization_id": str(org.id)})
        return await self.provision(org)

    async def integrity(self, org: Organization) -> list[TabReport]:
        if not org.spreadsheet_id:
            raise ConflictError("Create the spreadsheet first.")
        sheets = self._workspace.sheets(org.owner_user_id)
        return await check_integrity(sheets, org.spreadsheet_id, org.id)

    def repository[T: BaseRecord](
        self, org: Organization, tab: TabSchema, model: type[T], *, actor: str, audited: bool = True
    ) -> SheetsRepository[T]:
        """Storage for one entity of this organisation."""
        if not org.spreadsheet_id:
            raise SpreadsheetMissing("Create the finance spreadsheet first (Integrations).")
        return SheetsRepository(
            audited=audited,
            sheets=self._workspace.sheets(org.owner_user_id),
            spreadsheet_id=org.spreadsheet_id,
            tab=tab,
            model=model,
            write_lock=self._lock,
            idempotency=self._idempotency,
            actor=actor,
            retry=self._workspace.retry,
        )

    def finance_context(self, membership: Membership, *, actor: str) -> FinanceContext:
        """Repositories for every finance entity of this member's organisation."""
        return self.organization_context(
            membership.organization,
            is_manager=Role(membership.role) in MANAGERS,
            actor=actor,
        )

    def organization_context(
        self, org: Organization, *, is_manager: bool, actor: str
    ) -> FinanceContext:
        """Repositories for every finance entity of `org` (background jobs act
        without a membership). Building it does no I/O; repositories read
        only when used."""

        def repo[T: BaseRecord](tab: str, model: type[T], audited: bool = True):
            return self.repository(org, TAB_BY_NAME[tab], model, actor=actor, audited=audited)

        return FinanceContext(
            organization_id=org.id,
            base_currency=org.base_currency,
            timezone=org.timezone,
            is_manager=is_manager,
            lock=self._lock,
            customers=repo("Customers", Customer),
            vendors=repo("Vendors", Vendor),
            invoices=repo("Invoices", Invoice),
            invoice_items=repo("InvoiceItems", InvoiceItem, audited=False),
            expenses=repo("Expenses", Expense),
            expense_items=repo("ExpenseItems", ExpenseItem, audited=False),
            documents=repo("Documents", Document),
            approvals=repo("Approvals", ApprovalRequest),
            messages=repo("Messages", Message, audited=False),
            accounting=repo("AccountingSync", SyncRecord, audited=False),
            bank_accounts=repo("BankAccounts", BankAccount),
            bank_transactions=repo("BankTransactions", BankTransaction),
            employees=repo("Employees", Employee),
            reimbursements=repo("Reimbursements", Reimbursement),
            payroll_runs=repo("PayrollRuns", PayrollRun),
            payslips=repo("Payslips", Payslip),
            actor=actor,
        )
