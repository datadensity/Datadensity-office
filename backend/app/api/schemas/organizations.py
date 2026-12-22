import uuid
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.approvals.policy import Approvers
from app.db.models import Invitation, Membership, Role
from app.finance.currency import is_currency
from app.finance.invoice_profile import InvoiceProfile
from app.services.organization_service import invoice_profile


def _valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown IANA time zone") from exc
    return value


OrgName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def _known_currency(value: str) -> str:
    if not is_currency(value):
        raise ValueError("Unknown ISO 4217 currency code")
    return value


CurrencyCode = Annotated[
    str, StringConstraints(pattern=r"^[A-Z]{3}$"), AfterValidator(_known_currency)
]
TimeZone = Annotated[str, AfterValidator(_valid_timezone)]


class OrganizationCreate(BaseModel):
    name: OrgName
    base_currency: CurrencyCode
    timezone: TimeZone


class OrganizationUpdate(BaseModel):
    name: OrgName | None = None
    base_currency: CurrencyCode | None = None
    timezone: TimeZone | None = None
    # Approval policy: the owner only.
    approvers: Approvers | None = None
    self_approval: bool | None = None
    # Weekly spreadsheet backups in Drive: owners and admins.
    automatic_backups: bool | None = None
    # Printed on invoices: owners and admins. Replaces the whole profile.
    invoice_profile: InvoiceProfile | None = None
    version: int = Field(description="The version you last read. Stale versions are rejected.")


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    base_currency: str
    timezone: str
    role: Role
    spreadsheet_url: str | None
    approvers: Approvers
    self_approval: bool
    automatic_backups: bool
    invoice_profile: InvoiceProfile
    version: int
    created_at: datetime

    @classmethod
    def from_membership(cls, m: Membership) -> "OrganizationOut":
        org = m.organization
        return cls(
            id=org.id,
            name=org.name,
            base_currency=org.base_currency,
            timezone=org.timezone,
            role=Role(m.role),
            spreadsheet_url=org.spreadsheet_url,
            approvers=Approvers(org.approvers),
            self_approval=org.self_approval,
            automatic_backups=org.automatic_backups,
            invoice_profile=invoice_profile(org),
            version=org.version,
            created_at=org.created_at,
        )


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    email: str
    name: str | None
    role: Role
    joined_at: datetime

    @classmethod
    def from_membership(cls, m: Membership) -> "MemberOut":
        return cls(
            user_id=m.user.id,
            email=m.user.email,
            name=m.user.name,
            role=Role(m.role),
            joined_at=m.created_at,
        )


InvitableRole = Literal[Role.ADMIN, Role.MEMBER]


class InvitationIn(BaseModel):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$"
        ),
    ]
    role: InvitableRole = Role.MEMBER


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: Role
    created_at: datetime
    expires_at: datetime

    @classmethod
    def of(cls, i: Invitation) -> "InvitationOut":
        return cls(
            id=i.id,
            email=i.email,
            role=Role(i.role),
            created_at=i.created_at,
            expires_at=i.expires_at,
        )


class RoleIn(BaseModel):
    role: InvitableRole
