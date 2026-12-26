"""The mail memory (D-056): what it holds, and forgetting it.

GET    /organizations/{id}/mail-memory   counts, since when, search by meaning on/off
DELETE /organizations/{id}/mail-memory   forget every stored email (owner only)

Search itself goes through the copilot (POST /organizations/{id}/copilot).
"""

import uuid

from fastapi import APIRouter, Request, Response, status

from app.api.deps import CurrentUserDep, DbDep, OrganizationServiceDep
from app.api.schemas.mail_memory import MailMemoryOut
from app.db.models import Role
from app.services.mail_memory.store import MailStore
from app.services.organization_service import MANAGERS

router = APIRouter(prefix="/organizations/{organization_id}/mail-memory", tags=["mail memory"])


@router.get("", response_model=MailMemoryOut)
async def status_of(
    organization_id: uuid.UUID,
    request: Request,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    db: DbDep,
) -> MailMemoryOut:
    membership = await orgs.get_membership(user, organization_id)
    search = request.app.state.mail_search
    stats = await MailStore(db).stats(organization_id)
    return MailMemoryOut(
        enabled=search is not None,
        by_meaning=bool(search and search.by_meaning),
        can_search=membership.role in MANAGERS,
        can_forget=membership.role == Role.OWNER,
        emails=stats.messages,
        pieces=stats.pieces,
        pieces_with_meaning=stats.with_meaning,
        documents=stats.facts,
        since=stats.since,
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def forget(
    organization_id: uuid.UUID, user: CurrentUserDep, orgs: OrganizationServiceDep, db: DbDep
) -> Response:
    """The emails stay in Gmail; new mail is kept again from now on while Gmail
    stays connected."""
    await orgs.get_membership(user, organization_id, roles=frozenset({Role.OWNER}))
    await MailStore(db).forget(organization_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
