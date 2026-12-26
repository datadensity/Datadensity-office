"""FastAPI dependencies.

Routes obtain services through these functions rather than constructing them,
so tests can swap implementations with `app.dependency_overrides`. Long-lived
objects (engine, Google client, cipher) live on `app.state`, created once in
`create_app`.
"""

import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.policy import Approver
from app.core.config import Settings
from app.core.errors import AuthenticationError, NotFoundError
from app.db.models import Role, User
from app.db.session import session_scope
from app.integrations.google_oauth import GoogleOAuthClient
from app.jobs.queue import JobQueue
from app.services.accounting.setup import AccountingSetup
from app.services.approvals.service import ApprovalService
from app.services.auth_service import AuthService
from app.services.channels.messages import MessageService
from app.services.channels.setup import ChannelSetup
from app.services.channels.webhooks import Webhooks
from app.services.copilot import CopilotService
from app.services.documents.service import DocumentService
from app.services.documents.store import DriveDocumentStore
from app.services.finance.context import FinanceContext
from app.services.google_credential_service import GoogleCredentialService
from app.services.health_service import HealthService
from app.services.mail_memory.imports import ImportStates
from app.services.maintenance.backups import BackupService
from app.services.maintenance.drive_events import queue_arrange
from app.services.maintenance.integrity import IntegrityService
from app.services.maintenance.monitor import JobMonitor
from app.services.organization_service import MANAGERS, OrganizationService, approval_policy
from app.services.session_service import SessionService
from app.services.spreadsheet_service import SpreadsheetMissing, SpreadsheetService

# --- App-level objects ------------------------------------------------------------


def get_app_settings(request: Request) -> Settings:
    """The settings this app instance was created with (not the process global)."""
    return request.app.state.settings


def get_health_service(request: Request) -> HealthService:
    return request.app.state.health_service


def get_google_client(request: Request) -> GoogleOAuthClient:
    return request.app.state.google_oauth


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
GoogleClientDep = Annotated[GoogleOAuthClient, Depends(get_google_client)]


# --- Per-request database session ---------------------------------------------------


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in session_scope(request.app.state.session_factory):
        yield session


# scope="function": commit before the response is sent, so a client never reads
# stale data right after a successful write, and commit errors reach the client.
DbDep = Annotated[AsyncSession, Depends(get_db, scope="function")]


# --- Services -------------------------------------------------------------------------


def get_session_service(db: DbDep, settings: SettingsDep) -> SessionService:
    return SessionService(
        db,
        timedelta(days=settings.session_ttl_days),
        timedelta(hours=settings.session_idle_hours),
    )


SessionServiceDep = Annotated[SessionService, Depends(get_session_service)]


def get_credential_service(
    request: Request, db: DbDep, google: GoogleClientDep
) -> GoogleCredentialService:
    return GoogleCredentialService(db, request.app.state.token_cipher, google)


CredentialServiceDep = Annotated[GoogleCredentialService, Depends(get_credential_service)]


def get_auth_service(
    request: Request,
    db: DbDep,
    google: GoogleClientDep,
    sessions: SessionServiceDep,
    credentials: CredentialServiceDep,
) -> AuthService:
    return AuthService(db, google, request.app.state.state_signer, sessions, credentials)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_organization_service(db: DbDep) -> OrganizationService:
    return OrganizationService(db)


OrganizationServiceDep = Annotated[OrganizationService, Depends(get_organization_service)]


def get_spreadsheet_service(
    request: Request, db: DbDep, credentials: CredentialServiceDep
) -> SpreadsheetService:
    state = request.app.state
    return SpreadsheetService(
        db, state.google_workspace, credentials, state.write_lock, state.idempotency
    )


SpreadsheetServiceDep = Annotated[SpreadsheetService, Depends(get_spreadsheet_service)]


# --- Identity -----------------------------------------------------------------------


def session_token(request: Request, settings: SettingsDep) -> str | None:
    return request.cookies.get(settings.session_cookie_name)


SessionTokenDep = Annotated[str | None, Depends(session_token)]


async def get_optional_user(token: SessionTokenDep, sessions: SessionServiceDep) -> User | None:
    return await sessions.resolve(token) if token else None


async def get_current_user(user: Annotated[User | None, Depends(get_optional_user)]) -> User:
    if user is None:
        raise AuthenticationError("Sign in required")
    return user


OptionalUserDep = Annotated[User | None, Depends(get_optional_user)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]


# --- Organisation isolation --------------------------------------------------------------


async def organization_guard(
    request: Request, user: OptionalUserDep, orgs: OrganizationServiceDep
) -> None:
    """Router-level: a route under /organizations/{organization_id} is refused
    unless the caller is a member, before its body is read or validated. One
    check for every organisation route (roles are checked by the services)."""
    raw = request.path_params.get("organization_id")
    if raw is None:
        return
    if user is None:
        raise AuthenticationError("Sign in required")
    try:
        organization_id = uuid.UUID(str(raw))
    except ValueError:
        raise NotFoundError("Organization not found") from None
    await orgs.get_membership(user, organization_id)


OrganizationGuard = Depends(organization_guard)

# Changes under these paths can add, link or alter what is filed in Drive (the
# organisation itself too: its invoice details are printed on the PDFs).
FILED_PATHS = re.compile(
    r"/organizations/[^/]+(/(documents|invoices|expenses|customers|vendors|approvals"
    r"|copilot|backups)(/|$)|$)"
)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


async def arrange_drive_after_change(request: Request) -> AsyncIterator[None]:
    """Router-level: after a successful change that may affect what is filed,
    queue a Drive folder pass (D-044). Skipped when the route raised."""
    yield
    if request.method in SAFE_METHODS or not FILED_PATHS.search(request.url.path):
        return
    raw = request.path_params.get("organization_id")
    try:
        organization_id = uuid.UUID(str(raw))
    except ValueError:
        return
    await queue_arrange(request.app.state.job_queue, organization_id)


ArrangeDriveAfterChange = Depends(arrange_drive_after_change)


# --- Finance (one organisation per request) -------------------------------------------


async def get_finance(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> FinanceContext:
    """Any member may use the finance API; services enforce manager-only actions."""
    membership = await orgs.get_membership(user, organization_id)
    return spreadsheets.finance_context(membership, actor=f"user:{user.email}")


FinanceDep = Annotated[FinanceContext, Depends(get_finance)]


async def get_documents(
    request: Request,
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
    settings: SettingsDep,
) -> DocumentService:
    membership = await orgs.get_membership(user, organization_id)
    org = membership.organization
    ctx = spreadsheets.finance_context(membership, actor=f"user:{user.email}")
    if not org.drive_folder_id:
        raise SpreadsheetMissing("Create the finance spreadsheet first (Integrations).")
    store = DriveDocumentStore(
        request.app.state.google_workspace.drive(org.owner_user_id), org.drive_folder_id
    )
    return DocumentService(
        ctx,
        store,
        request.app.state.job_queue,
        organization_name=org.name,
        max_bytes=settings.max_upload_mb * 1024 * 1024,
    )


DocumentsDep = Annotated[DocumentService, Depends(get_documents)]


async def get_copilot(
    request: Request,
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> CopilotService:
    membership = await orgs.get_membership(user, organization_id)
    return CopilotService(
        spreadsheets.finance_context(membership, actor=f"user:{user.email}"),
        request.app.state.copilot_model,
        organization_name=membership.organization.name,
        mail=request.app.state.mail_search,
        mail_allowed=membership.role in MANAGERS,
    )


CopilotDep = Annotated[CopilotService, Depends(get_copilot)]


async def get_approvals(
    request: Request,
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> ApprovalService:
    membership = await orgs.get_membership(user, organization_id)
    actor = f"user:{user.email}"
    return ApprovalService(
        spreadsheets.finance_context(membership, actor=actor),
        Approver(actor=actor, role=Role(membership.role)),
        approval_policy(membership.organization),
        request.app.state.job_queue,
    )


ApprovalsDep = Annotated[ApprovalService, Depends(get_approvals)]


# --- Channels (Phase 8) -------------------------------------------------------------------


def get_channel_setup(request: Request, db: DbDep, settings: SettingsDep) -> ChannelSetup:
    state = request.app.state
    return ChannelSetup(
        db,
        state.token_cipher,
        state.channels,
        state.job_queue,
        settings,
        state.google_workspace.tokens,
        ImportStates(state.session_factory, state.job_queue)
        if settings.mail_memory_enabled
        else None,
    )


ChannelSetupDep = Annotated[ChannelSetup, Depends(get_channel_setup)]


def get_accounting_setup(request: Request, db: DbDep, settings: SettingsDep) -> AccountingSetup:
    state = request.app.state
    return AccountingSetup(db, state.token_cipher, state.accounting, state.job_queue, settings)


AccountingSetupDep = Annotated[AccountingSetup, Depends(get_accounting_setup)]


def get_webhooks(request: Request, settings: SettingsDep) -> Webhooks:
    state = request.app.state
    return Webhooks(state.channels, state.job_queue, memory=settings.mail_memory_enabled)


WebhooksDep = Annotated[Webhooks, Depends(get_webhooks)]


async def get_messages(
    request: Request,
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> MessageService:
    membership = await orgs.get_membership(user, organization_id)
    return MessageService(
        spreadsheets.finance_context(membership, actor=f"user:{user.email}"),
        viewer_email=user.email,
        queue=request.app.state.job_queue,
    )


MessagesDep = Annotated[MessageService, Depends(get_messages)]


# --- Maintenance (Phase 11) -------------------------------------------------------------


@dataclass
class MaintenanceTools:
    monitor: JobMonitor
    backups: BackupService
    integrity: IntegrityService
    queue: JobQueue


def get_maintenance(
    request: Request, db: DbDep, spreadsheets: SpreadsheetServiceDep
) -> MaintenanceTools:
    state = request.app.state
    return MaintenanceTools(
        monitor=JobMonitor(db),
        backups=BackupService(db, state.google_workspace, spreadsheets, state.write_lock),
        integrity=IntegrityService(db, spreadsheets),
        queue=state.job_queue,
    )


MaintenanceDep = Annotated[MaintenanceTools, Depends(get_maintenance)]


def get_job_monitor(db: DbDep) -> JobMonitor:
    return JobMonitor(db)


JobMonitorDep = Annotated[JobMonitor, Depends(get_job_monitor)]
