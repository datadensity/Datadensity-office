"""Organisations and memberships.

Every organisation access goes through `get_membership`, which both loads the
organisation and proves the user belongs to it. A non-member gets "not found",
never "forbidden", so organisation IDs cannot be probed.

Team rules (Phase 7):
- Owners and admins invite; only the owner invites admins.
- Only the owner changes roles and the approval policy (an admin could
  otherwise grant themselves the right to approve).
- The owner removes anyone but themselves; admins remove members; anyone may
  leave, except the owner.
- An invitation becomes a membership at the invitee's next sign-in with a
  verified Google account of that address (`accept_invitations`).
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.approvals.policy import ApprovalPolicy, Approvers
from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.db.base import utc_now
from app.db.models import Invitation, Membership, Organization, Role, User
from app.finance.invoice_profile import InvoiceProfile

MANAGERS = frozenset({Role.OWNER, Role.ADMIN})
INVITATION_TTL = timedelta(days=14)


@dataclass(frozen=True)
class OrganizationChanges:
    name: str | None = None
    base_currency: str | None = None
    timezone: str | None = None
    approvers: Approvers | None = None
    self_approval: bool | None = None
    automatic_backups: bool | None = None
    invoice_profile: InvoiceProfile | None = None

    @property
    def touches_policy(self) -> bool:
        return self.approvers is not None or self.self_approval is not None


def invoice_profile(org: Organization) -> InvoiceProfile:
    """The stored profile; empty when none was saved."""
    if not org.invoice_profile:
        return InvoiceProfile()
    return InvoiceProfile.model_validate_json(org.invoice_profile)


def approval_policy(org: Organization) -> ApprovalPolicy:
    return ApprovalPolicy(approvers=Approvers(org.approvers), self_approval=org.self_approval)


class OrganizationService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def create(self, owner: User, name: str, base_currency: str, timezone: str) -> Membership:
        org = Organization(
            name=name, base_currency=base_currency, timezone=timezone, owner_user_id=owner.id
        )
        self._db.add(org)
        await self._db.flush()
        membership = Membership(organization_id=org.id, user_id=owner.id, role=Role.OWNER)
        self._db.add(membership)
        await self._db.flush()
        await self._db.refresh(membership)
        return membership

    async def list_for_user(self, user: User) -> list[Membership]:
        result = await self._db.scalars(
            select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at)
        )
        return list(result)

    async def get_membership(
        self, user: User, organization_id: uuid.UUID, *, roles: frozenset[Role] | None = None
    ) -> Membership:
        membership = await self._db.scalar(
            select(Membership).where(
                Membership.organization_id == organization_id, Membership.user_id == user.id
            )
        )
        if membership is None:
            raise NotFoundError("Organization not found", details={"id": str(organization_id)})
        if roles is not None and Role(membership.role) not in roles:
            raise PermissionDeniedError("Your role does not allow this action")
        return membership

    async def update(
        self,
        user: User,
        organization_id: uuid.UUID,
        changes: OrganizationChanges,
        *,
        expected_version: int,
    ) -> Membership:
        membership = await self.get_membership(user, organization_id, roles=MANAGERS)
        if changes.touches_policy and membership.role != Role.OWNER:
            raise PermissionDeniedError("Only the owner can change the approval policy.")
        org = membership.organization
        if org.version != expected_version:
            raise ConflictError(
                "Organization was changed by someone else. Reload and try again.",
                details={"expected_version": expected_version, "actual_version": org.version},
            )
        for field in (
            "name",
            "base_currency",
            "timezone",
            "approvers",
            "self_approval",
            "automatic_backups",
        ):
            value = getattr(changes, field)
            if value is not None:
                setattr(org, field, value)
        if changes.invoice_profile is not None:
            org.invoice_profile = changes.invoice_profile.model_dump_json(exclude_none=True)
        org.updated_at = utc_now()
        try:
            await self._db.flush()  # bumps `version`; fails if another writer got there first
        except StaleDataError as exc:
            raise ConflictError(
                "Organization was changed by someone else. Reload and try again."
            ) from exc
        return membership

    async def list_members(self, user: User, organization_id: uuid.UUID) -> list[Membership]:
        await self.get_membership(user, organization_id)
        result = await self._db.scalars(
            select(Membership)
            .where(Membership.organization_id == organization_id)
            .order_by(Membership.created_at)
        )
        return list(result)

    # --- Team --------------------------------------------------------------------------

    async def change_role(
        self, user: User, organization_id: uuid.UUID, member_user_id: uuid.UUID, role: Role
    ) -> Membership:
        await self.get_membership(user, organization_id, roles=frozenset({Role.OWNER}))
        if role == Role.OWNER:
            raise PermissionDeniedError("Ownership can't be transferred here.")
        member = await self._member(organization_id, member_user_id)
        if member.role == Role.OWNER:
            raise PermissionDeniedError("The owner's role can't be changed.")
        member.role = role
        await self._db.flush()
        return member

    async def remove_member(
        self, user: User, organization_id: uuid.UUID, member_user_id: uuid.UUID
    ) -> None:
        me = await self.get_membership(user, organization_id)
        member = await self._member(organization_id, member_user_id)
        if member.role == Role.OWNER:
            raise PermissionDeniedError("The owner can't be removed.")
        allowed = (
            member.user_id == user.id  # leaving
            or me.role == Role.OWNER
            or (me.role == Role.ADMIN and member.role == Role.MEMBER)
        )
        if not allowed:
            raise PermissionDeniedError("Your role does not allow removing this member.")
        await self._db.delete(member)
        await self._db.flush()

    async def list_invitations(self, user: User, organization_id: uuid.UUID) -> list[Invitation]:
        await self.get_membership(user, organization_id, roles=MANAGERS)
        result = await self._db.scalars(
            select(Invitation)
            .where(Invitation.organization_id == organization_id)
            .order_by(Invitation.created_at)
        )
        return list(result)

    async def invite(
        self, user: User, organization_id: uuid.UUID, email: str, role: Role
    ) -> Invitation:
        me = await self.get_membership(user, organization_id, roles=MANAGERS)
        if role == Role.OWNER:
            raise PermissionDeniedError("Invite as an admin or a member.")
        if role == Role.ADMIN and me.role != Role.OWNER:
            raise PermissionDeniedError("Only the owner can invite admins.")
        address = email.strip().lower()
        already = await self._db.scalar(
            select(Membership)
            .join(User, Membership.user_id == User.id)
            .where(Membership.organization_id == organization_id, func.lower(User.email) == address)
        )
        if already is not None:
            raise ConflictError(f"{address} is already a member.")
        invitation = await self._db.scalar(
            select(Invitation).where(
                Invitation.organization_id == organization_id, Invitation.email == address
            )
        )
        if invitation is None:  # inviting again renews the invitation
            invitation = Invitation(organization_id=organization_id, email=address)
            self._db.add(invitation)
        invitation.role = role
        invitation.invited_by_user_id = user.id
        invitation.created_at = utc_now()
        invitation.expires_at = invitation.created_at + INVITATION_TTL
        await self._db.flush()
        return invitation

    async def revoke_invitation(
        self, user: User, organization_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> None:
        await self.get_membership(user, organization_id, roles=MANAGERS)
        await self._db.execute(
            delete(Invitation).where(
                Invitation.id == invitation_id, Invitation.organization_id == organization_id
            )
        )

    async def accept_invitations(self, user: User) -> int:
        """Join every organisation that invited this (verified) address."""
        invitations = list(
            await self._db.scalars(
                select(Invitation).where(
                    Invitation.email == user.email.strip().lower(),
                    Invitation.expires_at > utc_now(),
                )
            )
        )
        joined = 0
        for invitation in invitations:
            member = await self._db.scalar(
                select(Membership).where(
                    Membership.organization_id == invitation.organization_id,
                    Membership.user_id == user.id,
                )
            )
            if member is None:
                self._db.add(
                    Membership(
                        organization_id=invitation.organization_id,
                        user_id=user.id,
                        role=invitation.role,
                    )
                )
                joined += 1
            await self._db.delete(invitation)
        await self._db.flush()
        return joined

    async def _member(self, organization_id: uuid.UUID, user_id: uuid.UUID) -> Membership:
        member = await self._db.scalar(
            select(Membership).where(
                Membership.organization_id == organization_id, Membership.user_id == user_id
            )
        )
        if member is None:
            raise NotFoundError("Member not found", details={"user_id": str(user_id)})
        return member
