"""The company memory (D-056, D-058): what it holds, bringing the past in, and
forgetting it.

GET    /organizations/{id}/mail-memory            counts, imports, search by meaning on/off
POST   /organizations/{id}/mail-memory/import     import the past again (owners and admins)
POST   /organizations/{id}/mail-memory/whatsapp   a chat exported from WhatsApp (same)
DELETE /organizations/{id}/mail-memory            forget everything (owner only)

Search itself goes through the copilot (POST /organizations/{id}/copilot).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, Response, UploadFile, status
from sqlalchemy import select

from app.api.deps import CurrentUserDep, DbDep, OrganizationServiceDep, SettingsDep
from app.api.schemas.mail_memory import ImportedChatOut, MailMemoryOut, MemoryImportOut
from app.core.errors import ConflictError, DomainValidationError
from app.core.rate_limit import RateLimit
from app.db.models import Channel, ChannelConnection, Role
from app.mail_memory.whatsapp_export import NotAChat
from app.services.mail_memory.chats import WhatsAppExports
from app.services.mail_memory.imports import EMAIL, RECORDS, SLACK, ImportStates
from app.services.mail_memory.store import MailStore
from app.services.organization_service import MANAGERS

router = APIRouter(prefix="/organizations/{organization_id}/mail-memory", tags=["company memory"])


def _states(request: Request) -> ImportStates:
    if request.app.state.mail_search is None:
        raise ConflictError("The company memory is turned off on this server.")
    return ImportStates(request.app.state.session_factory, request.app.state.job_queue)


@router.get("", response_model=MailMemoryOut)
async def status_of(
    organization_id: uuid.UUID,
    request: Request,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    settings: SettingsDep,
    db: DbDep,
) -> MailMemoryOut:
    membership = await orgs.get_membership(user, organization_id)
    search = request.app.state.mail_search
    stats = await MailStore(db).stats(organization_id)
    imports = await _states(request).all(organization_id) if search is not None else []
    return MailMemoryOut(
        enabled=search is not None,
        by_meaning=bool(search and search.by_meaning),
        can_search=membership.role in MANAGERS,
        can_forget=membership.role == Role.OWNER,
        emails=stats.by_source.get("email", 0),
        slack=stats.by_source.get("slack", 0),
        whatsapp=stats.by_source.get("whatsapp", 0),
        files=stats.by_source.get("document", 0),
        pieces=stats.pieces,
        pieces_with_meaning=stats.with_meaning,
        documents=stats.facts,
        since=stats.since,
        history_years=settings.memory_history_years,
        imports=[MemoryImportOut.of(i) for i in imports],
    )


@router.post("/import", status_code=status.HTTP_202_ACCEPTED)
async def import_past(
    organization_id: uuid.UUID,
    request: Request,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    db: DbDep,
) -> Response:
    """Past mail, Slack messages and the app's own records, from the start; what is
    stored already is skipped. Also turns imports back on after a Forget."""
    membership = await orgs.get_membership(user, organization_id, roles=MANAGERS)
    states = _states(request)
    connected = await db.execute(
        select(ChannelConnection.channel, ChannelConnection.external_account).where(
            ChannelConnection.organization_id == organization_id
        )
    )
    for channel, account in connected.all():
        if channel in (Channel.GMAIL, Channel.SLACK):
            source = EMAIL if channel == Channel.GMAIL else SLACK
            await states.start(organization_id, source, account)
    org = membership.organization
    if org.spreadsheet_id and org.drive_folder_id:
        await states.start(organization_id, RECORDS)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post(
    "/whatsapp",
    response_model=ImportedChatOut,
    dependencies=[RateLimit("memory-upload", per_minute=30, by="user")],
)
async def import_whatsapp(
    organization_id: uuid.UUID,
    request: Request,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    settings: SettingsDep,
    file: Annotated[UploadFile, File(description=".txt or .zip from Export chat")],
    name: Annotated[str, Form(max_length=120)] = "",
) -> ImportedChatOut:
    await orgs.get_membership(user, organization_id, roles=MANAGERS)
    _states(request)  # refused when the memory is off
    limit = settings.max_upload_mb * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise DomainValidationError(
            f"The file is over {settings.max_upload_mb} MB. Export the chat without media."
        )
    exports = WhatsAppExports(request.app.state.session_factory, request.app.state.job_queue)
    try:
        chat = await exports.add(organization_id, content, file.filename or "", name)
    except NotAChat as exc:
        raise DomainValidationError(str(exc)) from exc
    return ImportedChatOut.of(chat)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def forget(
    organization_id: uuid.UUID,
    request: Request,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    db: DbDep,
) -> Response:
    """The originals stay where they are. New items are kept again from now on; the
    past comes back only when someone imports it again."""
    await orgs.get_membership(user, organization_id, roles=frozenset({Role.OWNER}))
    if request.app.state.mail_search is not None:
        await _states(request).stop_all(organization_id)
    await MailStore(db).forget(organization_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
