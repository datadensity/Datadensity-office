import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUserDep, OrganizationServiceDep
from app.api.schemas.organizations import (
    InvitationIn,
    InvitationOut,
    MemberOut,
    OrganizationCreate,
    OrganizationOut,
    OrganizationUpdate,
    RoleIn,
)
from app.services.organization_service import OrganizationChanges

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.post("", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: OrganizationCreate, user: CurrentUserDep, orgs: OrganizationServiceDep
) -> OrganizationOut:
    membership = await orgs.create(user, body.name, body.base_currency, body.timezone)
    return OrganizationOut.from_membership(membership)


@router.get("", response_model=list[OrganizationOut])
async def list_organizations(
    user: CurrentUserDep, orgs: OrganizationServiceDep
) -> list[OrganizationOut]:
    return [OrganizationOut.from_membership(m) for m in await orgs.list_for_user(user)]


@router.get("/{organization_id}", response_model=OrganizationOut)
async def get_organization(
    organization_id: uuid.UUID, user: CurrentUserDep, orgs: OrganizationServiceDep
) -> OrganizationOut:
    return OrganizationOut.from_membership(await orgs.get_membership(user, organization_id))


@router.patch("/{organization_id}", response_model=OrganizationOut)
async def update_organization(
    organization_id: uuid.UUID,
    body: OrganizationUpdate,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
) -> OrganizationOut:
    membership = await orgs.update(
        user,
        organization_id,
        OrganizationChanges(
            name=body.name,
            base_currency=body.base_currency,
            timezone=body.timezone,
            approvers=body.approvers,
            self_approval=body.self_approval,
            automatic_backups=body.automatic_backups,
            invoice_profile=body.invoice_profile,
        ),
        expected_version=body.version,
    )
    return OrganizationOut.from_membership(membership)


@router.get("/{organization_id}/members", response_model=list[MemberOut])
async def list_members(
    organization_id: uuid.UUID, user: CurrentUserDep, orgs: OrganizationServiceDep
) -> list[MemberOut]:
    return [MemberOut.from_membership(m) for m in await orgs.list_members(user, organization_id)]


@router.patch("/{organization_id}/members/{user_id}", response_model=MemberOut)
async def change_member_role(
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    body: RoleIn,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
) -> MemberOut:
    """The owner only."""
    member = await orgs.change_role(user, organization_id, user_id, body.role)
    return MemberOut.from_membership(member)


@router.delete("/{organization_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
) -> Response:
    await orgs.remove_member(user, organization_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{organization_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(
    organization_id: uuid.UUID, user: CurrentUserDep, orgs: OrganizationServiceDep
) -> list[InvitationOut]:
    return [InvitationOut.of(i) for i in await orgs.list_invitations(user, organization_id)]


@router.post(
    "/{organization_id}/invitations",
    response_model=InvitationOut,
    status_code=status.HTTP_201_CREATED,
)
async def invite(
    organization_id: uuid.UUID,
    body: InvitationIn,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
) -> InvitationOut:
    """The invitee joins by signing in with Google using this address."""
    return InvitationOut.of(await orgs.invite(user, organization_id, body.email, body.role))


@router.delete(
    "/{organization_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_invitation(
    organization_id: uuid.UUID,
    invitation_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
) -> Response:
    await orgs.revoke_invitation(user, organization_id, invitation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
