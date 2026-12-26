"""The long-lived objects of a Datadensity office process.

Built once per process, by the API (`main.create_app`) or by a standalone
worker (`python -m app.worker`), so both run the same code with the same
configuration. Tests substitute Google's endpoints and the document reader.
"""

import contextlib
import functools
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta

import httpx2 as httpx
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.accounting.adapter import AccountingAdapter
from app.copilot.understanding import CopilotModel
from app.core.config import Settings
from app.core.security import TokenCipher
from app.db.models import Organization
from app.db.session import create_engine, create_session_factory
from app.documents.extraction import DocumentReader
from app.integrations.claude import create_client
from app.integrations.claude_copilot import ClaudeCopilot
from app.integrations.claude_reader import ClaudeDocumentReader
from app.integrations.google_api import GoogleAccessTokens, RetryPolicy
from app.integrations.google_oauth import GoogleOAuthClient
from app.integrations.slack import SlackClient
from app.integrations.voyage import VoyageEmbedder
from app.integrations.whatsapp import WhatsAppClient
from app.integrations.xero import XeroAdapter
from app.jobs.queue import ClaimedJob, JobQueue
from app.jobs.worker import Handler as JobHandler
from app.jobs.worker import JobError, JobWorker
from app.mail_memory.text import Embedder
from app.services.accounting.events import ACCOUNTING_SYNC
from app.services.accounting.jobs import AccountingPoller, AccountingSyncJob
from app.services.approvals.execution import EXECUTE_APPROVAL, ApprovalExecutor
from app.services.channels.approvals import CHANNEL_DECISION, ApprovalNotifier, ChannelDecider
from app.services.channels.events import NOTIFY_APPROVAL
from app.services.channels.gateway import ChannelClients, ChannelGateway
from app.services.channels.gmail_sync import GMAIL_SYNC, GmailPoller, GmailSync
from app.services.channels.pipeline import PROCESS_MESSAGE, MessagePipeline
from app.services.documents.processor import DocumentProcessor, OrganizationHandle
from app.services.documents.service import PROCESS_DOCUMENT
from app.services.documents.store import DriveDocumentStore
from app.services.google_credential_service import GoogleCredentialService
from app.services.hr.claim_notice import ReimbursementNoticeJob
from app.services.hr.employees import EMPLOYEE_RELIEVING, EMPLOYEE_WELCOME
from app.services.hr.files import EmployeeFiles
from app.services.hr.handle import HrHandle, HrUnavailable
from app.services.hr.payroll import PAYSLIP_EMAIL
from app.services.hr.payslip_notice import PayslipEmailJob
from app.services.hr.reimbursements import REIMBURSEMENT_NOTICE
from app.services.hr.relieving import EmployeeRelievingJob
from app.services.hr.welcome import EmployeeWelcomeJob
from app.services.mail_memory.chats import REMEMBER_CHAT
from app.services.mail_memory.history import MailHistory
from app.services.mail_memory.imports import (
    EMAIL,
    EMBED_MEMORY,
    MEMORY_IMPORT,
    RECORDS,
    SLACK,
    ImportStates,
    MemoryImportJob,
    MemoryPoller,
)
from app.services.mail_memory.indexer import INDEX_MAIL, MailIndexer
from app.services.mail_memory.records import DocumentMemory, RecordsImport
from app.services.mail_memory.search import MailSearch
from app.services.mail_memory.slack import SlackMemory
from app.services.maintenance.backups import BackupService
from app.services.maintenance.drive_events import ARRANGE_DRIVE, queue_arrange
from app.services.maintenance.drive_folders import DriveFolders
from app.services.maintenance.housekeeping import Housekeeping
from app.services.maintenance.integrity import IntegrityService
from app.services.maintenance.scheduler import (
    INTEGRITY_CHECK,
    SPREADSHEET_BACKUP,
    ArrangeDriveJob,
    BackupJob,
    IntegrityJob,
    Maintenance,
    MaintenancePoller,
)
from app.services.spreadsheet_service import GoogleWorkspace, SpreadsheetService
from app.storage.idempotency import IdempotencyStore
from app.storage.locks import WriteLock, create_write_lock

SYSTEM_ACTOR = "system:document-reader"
Poller = GmailPoller | AccountingPoller | MaintenancePoller | MemoryPoller
APPROVALS_ACTOR = "system:approvals"
ACCOUNTING_ACTOR = "system:accounting"


def _then_arrange(queue: JobQueue, handler: JobHandler) -> JobHandler:
    """After a job that may add, link or change records, tidy the Drive folder."""

    async def run(job: ClaimedJob) -> None:
        await handler(job)
        await queue_arrange(queue, job.organization_id)

    return run


@dataclass
class Runtime:
    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    google_oauth: GoogleOAuthClient
    google_http: httpx.AsyncClient
    token_cipher: TokenCipher
    workspace: GoogleWorkspace
    write_lock: WriteLock
    idempotency: IdempotencyStore
    job_queue: JobQueue
    document_reader: DocumentReader
    copilot_model: CopilotModel
    channels_http: httpx.AsyncClient
    channels: ChannelGateway
    accounting_http: httpx.AsyncClient
    accounting: AccountingAdapter
    embedder: Embedder | None  # search by meaning; None without a Voyage key (D-056)
    mail_search: MailSearch | None  # None when the mail memory is turned off
    voyage_http: httpx.AsyncClient

    @contextlib.asynccontextmanager
    async def open_maintenance(self, organization_id: uuid.UUID) -> AsyncIterator[Maintenance]:
        """Backups and integrity checks of one organisation (maintenance jobs)."""
        async with self.session_factory() as db:
            org = await db.get(Organization, organization_id)
            if org is None or not org.spreadsheet_id:
                raise JobError("The organisation has no spreadsheet.", retryable=False)
            credentials = GoogleCredentialService(db, self.token_cipher, self.google_oauth)
            if not await credentials.has_drive_access(org.owner_user_id):
                raise JobError("The owner's Google Drive is not connected.", retryable=False)
            spreadsheets = SpreadsheetService(
                db, self.workspace, credentials, self.write_lock, self.idempotency
            )
            yield Maintenance(
                db=db,
                org=org,
                backups=BackupService(db, self.workspace, spreadsheets, self.write_lock),
                integrity=IntegrityService(db, spreadsheets),
                drive=DriveFolders(db, self.workspace, spreadsheets),
                spreadsheets=spreadsheets,
            )

    @contextlib.asynccontextmanager
    async def open_organization(
        self, organization_id: uuid.UUID, actor: str = SYSTEM_ACTOR
    ) -> AsyncIterator[OrganizationHandle]:
        """Everything a background job needs to act on one organisation, as the
        system (with the owner's Google grant, like every request: D-011)."""
        async with self.session_factory() as db:
            org = await db.get(Organization, organization_id)
            if org is None:
                raise JobError("The organisation no longer exists.", retryable=False)
            if not org.drive_folder_id:
                raise JobError("The organisation has no Drive folder.", retryable=False)
            credentials = GoogleCredentialService(db, self.token_cipher, self.google_oauth)
            spreadsheets = SpreadsheetService(
                db, self.workspace, credentials, self.write_lock, self.idempotency
            )
            yield OrganizationHandle(
                name=org.name,
                base_currency=org.base_currency,
                ctx=spreadsheets.organization_context(org, is_manager=True, actor=actor),
                store=DriveDocumentStore(
                    self.workspace.drive(org.owner_user_id), org.drive_folder_id
                ),
            )

    @contextlib.asynccontextmanager
    async def open_hr(self, organization_id: uuid.UUID, actor: str) -> AsyncIterator[HrHandle]:
        """One organisation's HR without a signed-in person: the public onboarding
        form and the welcome job (D-048). Acts with the owner's Google grant."""
        async with self.session_factory() as db:
            org = await db.get(Organization, organization_id)
            if org is None or not org.spreadsheet_id or not org.drive_folder_id:
                raise HrUnavailable
            credentials = GoogleCredentialService(db, self.token_cipher, self.google_oauth)
            spreadsheets = SpreadsheetService(
                db, self.workspace, credentials, self.write_lock, self.idempotency
            )
            yield HrHandle(
                db=db,
                org=org,
                ctx=spreadsheets.organization_context(org, is_manager=True, actor=actor),
                files=EmployeeFiles(
                    self.workspace.drive(org.owner_user_id), org.id, org.drive_folder_id
                ),
            )

    def job_worker(self) -> JobWorker:
        memory = self.settings.mail_memory_enabled
        max_bytes = self.settings.max_upload_mb * 1024 * 1024
        documents = DocumentMemory(self.session_factory, max_bytes=max_bytes)
        indexer = MailIndexer(
            self.channels,
            self.session_factory,
            self.embedder,
            max_bytes=max_bytes,
            frontend_url=self.settings.frontend_url,
        )
        years = self.settings.memory_history_years
        slack = SlackMemory(self.channels, self.session_factory, years=years, max_bytes=max_bytes)
        processor = DocumentProcessor(
            self.open_organization,
            self.document_reader,
            max_bytes=max_bytes,
            on_read=documents if memory else None,
        )
        executor = ApprovalExecutor(
            functools.partial(self.open_organization, actor=APPROVALS_ACTOR), self.job_queue
        )
        frontend = self.settings.frontend_url
        pipeline = MessagePipeline(
            self.open_organization,
            self.channels,
            self.copilot_model,
            self.job_queue,
            frontend_url=frontend,
            max_bytes=max_bytes,
            mail=self.mail_search,
        )
        then_arrange = functools.partial(_then_arrange, self.job_queue)
        return JobWorker(
            self.job_queue,
            {
                PROCESS_DOCUMENT: then_arrange(processor),
                EXECUTE_APPROVAL: then_arrange(executor),
                PROCESS_MESSAGE: then_arrange(pipeline),
                GMAIL_SYNC: GmailSync(self.channels, self.job_queue, memory=memory),
                INDEX_MAIL: indexer,
                EMBED_MEMORY: indexer.embed_all,
                REMEMBER_CHAT: slack.remember,
                MEMORY_IMPORT: MemoryImportJob(
                    self.session_factory,
                    ImportStates(self.session_factory, self.job_queue),
                    {
                        EMAIL: MailHistory(
                            self.channels, self.session_factory, indexer, years=years
                        ),
                        SLACK: slack.history,
                        RECORDS: RecordsImport(
                            self.open_organization, self.session_factory, documents
                        ),
                    },
                    max_mb=self.settings.memory_max_mb,
                ),
                NOTIFY_APPROVAL: ApprovalNotifier(self.open_organization, self.channels, frontend),
                CHANNEL_DECISION: then_arrange(
                    ChannelDecider(self.open_organization, self.channels, self.job_queue)
                ),
                SPREADSHEET_BACKUP: then_arrange(BackupJob(self.open_maintenance)),
                ARRANGE_DRIVE: ArrangeDriveJob(self.open_maintenance),
                INTEGRITY_CHECK: IntegrityJob(self.open_maintenance),
                EMPLOYEE_WELCOME: EmployeeWelcomeJob(
                    self.open_hr, self.workspace.api, frontend_url=frontend
                ),
                REIMBURSEMENT_NOTICE: ReimbursementNoticeJob(
                    self.open_hr, self.workspace.api, frontend_url=frontend
                ),
                EMPLOYEE_RELIEVING: EmployeeRelievingJob(
                    self.open_hr, self.workspace.api, frontend_url=frontend
                ),
                PAYSLIP_EMAIL: PayslipEmailJob(
                    self.open_hr, self.workspace.api, frontend_url=frontend
                ),
                ACCOUNTING_SYNC: AccountingSyncJob(
                    functools.partial(self.open_organization, actor=ACCOUNTING_ACTOR),
                    self.session_factory,
                    self.token_cipher,
                    self.accounting,
                    self.job_queue,
                ),
            },
            poll_seconds=self.settings.job_poll_seconds,
        )

    def pollers(self) -> list[Poller]:
        """Periodic work (Gmail, accounting, maintenance); runs wherever the job worker runs."""
        s = self.settings
        found: list[Poller] = [
            MaintenancePoller(
                self.session_factory,
                self.job_queue,
                Housekeeping(
                    self.session_factory,
                    session_ttl=timedelta(days=s.session_ttl_days),
                    session_idle=timedelta(hours=s.session_idle_hours),
                ),
            )
        ]
        if s.mail_memory_enabled:
            found.append(
                MemoryPoller(self.session_factory, self.job_queue, embeds=self.embedder is not None)
            )
        if s.gmail_enabled:
            found.append(GmailPoller(self.channels, self.job_queue, minutes=s.gmail_poll_minutes))
        if s.xero_enabled:
            found.append(
                AccountingPoller(
                    self.session_factory,
                    self.token_cipher,
                    self.accounting,
                    self.job_queue,
                    minutes=s.accounting_poll_minutes,
                )
            )
        return found

    async def aclose(self) -> None:
        await self.google_oauth.aclose()
        await self.google_http.aclose()
        await self.channels_http.aclose()
        await self.accounting_http.aclose()
        await self.voyage_http.aclose()
        await self.engine.dispose()


def build_runtime(
    settings: Settings,
    *,
    google_oauth: GoogleOAuthClient | None = None,
    google_http: httpx.AsyncClient | None = None,
    google_retry: RetryPolicy | None = None,
    document_reader: DocumentReader | None = None,
    copilot_model: CopilotModel | None = None,
    channels_http: httpx.AsyncClient | None = None,
    accounting_http: httpx.AsyncClient | None = None,
    embedder: Embedder | None = None,
) -> Runtime:
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    google_oauth = google_oauth or GoogleOAuthClient(
        settings.google_client_id, settings.google_client_secret, settings.google_redirect_uri
    )
    google_http = google_http or httpx.AsyncClient(timeout=60.0)
    if document_reader is None or copilot_model is None:
        claude = create_client(settings)  # shared: one connection pool for both
        document_reader = document_reader or ClaudeDocumentReader(
            claude, model=settings.ai_model, effort=settings.ai_effort
        )
        copilot_model = copilot_model or ClaudeCopilot(
            claude, model=settings.ai_model, effort=settings.copilot_effort
        )
    token_cipher = TokenCipher(settings.token_encryption_keys)

    # Google access on behalf of users. Each token lookup uses its own short
    # DB session, independent of any request.
    async def load_refresh_token(user_id: uuid.UUID) -> str:
        async with session_factory() as db:
            return await GoogleCredentialService(db, token_cipher, google_oauth).refresh_token_for(
                user_id
            )

    async def forget_revoked_grant(user_id: uuid.UUID) -> None:
        async with session_factory() as db:
            await GoogleCredentialService(db, token_cipher, google_oauth).forget(user_id)
            await db.commit()

    tokens = GoogleAccessTokens(
        load_refresh_token, google_oauth.refresh_access_token, forget_revoked_grant
    )
    workspace = GoogleWorkspace(google_http, tokens, google_retry or RetryPolicy())
    # Slack and Meta APIs (tests pass a mock transport).
    channels_http = channels_http or httpx.AsyncClient(timeout=30.0)
    channels = ChannelGateway(
        session_factory,
        token_cipher,
        ChannelClients(
            slack=SlackClient(channels_http),
            whatsapp=WhatsAppClient(channels_http, version=settings.whatsapp_graph_version),
            workspace=workspace,
        ),
        max_bytes=settings.max_upload_mb * 1024 * 1024,
    )
    # Accounting software (tests pass a mock transport).
    accounting_http = accounting_http or httpx.AsyncClient(timeout=30.0)
    accounting = XeroAdapter(
        accounting_http,
        client_id=settings.xero_client_id,
        client_secret=settings.xero_client_secret.get_secret_value(),
        redirect_uri=settings.xero_redirect_uri,
        scopes=settings.xero_scopes,
    )
    # Mail memory (D-056): vectors from Voyage AI when a key is set (tests pass a fake).
    voyage_http = httpx.AsyncClient(timeout=60.0)
    if embedder is None and settings.voyage_api_key is not None:
        embedder = VoyageEmbedder(
            voyage_http,
            api_key=settings.voyage_api_key.get_secret_value(),
            model=settings.voyage_model,
        )
    mail_search = (
        MailSearch(session_factory, channels, embedder) if settings.mail_memory_enabled else None
    )
    return Runtime(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        google_oauth=google_oauth,
        google_http=google_http,
        token_cipher=token_cipher,
        workspace=workspace,
        write_lock=create_write_lock(engine),
        idempotency=IdempotencyStore(session_factory),
        job_queue=JobQueue(session_factory),
        document_reader=document_reader,
        copilot_model=copilot_model,
        channels_http=channels_http,
        channels=channels,
        accounting_http=accounting_http,
        accounting=accounting,
        embedder=embedder,
        mail_search=mail_search,
        voyage_http=voyage_http,
    )
