"""Response shapes for HR (D-048). Request bodies are the service inputs."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.hr.profile import HrProfile
from app.models.employees import Employee, EmployeeStatus, Gender, WelcomeStatus
from app.models.reimbursements import ReimbursementStatus
from app.services.hr.employees import EmployeeView, HrSettings, NewLink
from app.services.hr.files import FIELD
from app.services.hr.inputs import EmployeeUpdate
from app.services.hr.onboarding import OnboardingInfo
from app.services.hr.reimbursements import ClaimView


class EmployeeUpdateIn(EmployeeUpdate):
    version: int


class EmployeeOut(BaseModel):
    id: UUID
    version: int
    status: EmployeeStatus
    employee_code: str
    name: str
    designation: str
    department: str | None
    joining_date: date | None
    email: str | None
    phone: str | None
    date_of_birth: date | None
    gender: Gender | None
    blood_group: str | None
    father_or_spouse_name: str | None
    current_address: str | None
    permanent_address: str | None
    emergency_contact_name: str | None
    emergency_contact_relation: str | None
    emergency_contact_phone: str | None
    pan: str | None
    aadhaar_last4: str | None
    bank_account_name: str | None
    bank_account_number: str | None
    bank_ifsc: str | None
    files: list[str]  # kinds that exist: photo, aadhaar_front, ...
    onboarded_at: datetime | None
    policies_accepted_at: datetime | None
    policies_version: str | None
    welcome_status: WelcomeStatus | None
    welcome_sent_at: datetime | None
    welcome_error: str | None
    notes: str | None
    link_expires_at: datetime | None
    link_expired: bool
    portal_ready: bool
    portal_locked_until: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, v: EmployeeView) -> "EmployeeOut":
        e = v.employee
        data = e.model_dump()
        return cls(
            **{k: data[k] for k in cls.model_fields if k in data},
            files=[kind.value for kind, field in FIELD.items() if getattr(e, field)],
            link_expires_at=v.link_expires_at,
            link_expired=v.link_expired,
            portal_ready=v.portal_ready,
            portal_locked_until=v.portal_locked_until,
        )


class LinkOut(BaseModel):
    url: str
    expires_at: datetime

    @classmethod
    def of(cls, link: NewLink) -> "LinkOut":
        return cls(url=link.url, expires_at=link.expires_at)


class EmployeeCreatedOut(BaseModel):
    employee: EmployeeOut
    link: LinkOut


class HrSettingsOut(BaseModel):
    profile: HrProfile
    policies: str
    policies_version: str
    uses_default_policies: bool
    signatory_name: str
    signatory_title: str

    @classmethod
    def of(cls, s: HrSettings) -> "HrSettingsOut":
        return cls(
            profile=s.profile,
            policies=s.policies,
            policies_version=s.policies_version,
            uses_default_policies=s.uses_default_policies,
            signatory_name=s.signatory_name,
            signatory_title=s.signatory_title,
        )


class OnboardingInfoOut(BaseModel):
    organization: str
    name: str
    designation: str
    department: str | None
    joining_date: date | None
    expires_at: datetime
    policies: str
    policies_version: str

    @classmethod
    def of(cls, i: OnboardingInfo) -> "OnboardingInfoOut":
        return cls(**i.__dict__)


class OnboardedOut(BaseModel):
    employee_code: str
    email: str


# --- Employee portal and reimbursements (D-049) ------------------------------------------


class PortalSignIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    pin: str = Field(min_length=1, max_length=12)


class PortalSessionOut(BaseModel):
    expires_at: datetime


class PinChange(BaseModel):
    current_pin: str = Field(min_length=1, max_length=12)
    new_pin: str


class PinSet(BaseModel):
    pin: str


class PinResetInfoOut(BaseModel):
    organization: str
    name: str
    employee_code: str


class PortalMeOut(BaseModel):
    organization: str
    employee_code: str
    name: str
    designation: str
    department: str | None
    joining_date: date | None
    email: str | None
    phone: str | None
    bank_account_last4: str | None  # where reimbursements are paid
    currency: str

    @classmethod
    def of(cls, organization: str, e: Employee, currency: str) -> "PortalMeOut":
        account = e.bank_account_number
        return cls(
            organization=organization,
            employee_code=e.employee_code,
            name=e.name,
            designation=e.designation,
            department=e.department,
            joining_date=e.joining_date,
            email=e.email,
            phone=e.phone,
            bank_account_last4=account[-4:] if account else None,
            currency=currency,
        )


_COMPUTED = frozenset({"status", "has_receipt", "expense_category"})


class PortalClaimOut(BaseModel):
    """A claim as its employee sees it."""

    id: UUID
    version: int
    status: ReimbursementStatus
    claim_number: str
    expense_date: date
    category: str
    description: str
    amount: Decimal
    currency: str
    has_receipt: bool
    no_receipt_reason: str | None
    submitted_at: datetime
    decided_at: datetime | None
    decision_note: str | None
    paid_at: datetime | None
    payment_reference: str | None

    @classmethod
    def of(cls, v: ClaimView) -> "PortalClaimOut":
        c = v.claim
        data = c.model_dump()
        return cls(
            **{k: data[k] for k in cls.model_fields if k in data and k not in _COMPUTED},
            status=v.status,
            has_receipt=bool(c.receipt_file_id),
        )


class ReimbursementOut(PortalClaimOut):
    """A claim as an owner or admin sees it."""

    employee_id: UUID
    employee_code: str
    employee_name: str
    decided_by: str | None
    expense_id: UUID | None
    expense_category: str

    @classmethod
    def of(cls, v: ClaimView) -> "ReimbursementOut":
        c = v.claim
        data = c.model_dump()
        return cls(
            **{k: data[k] for k in cls.model_fields if k in data and k not in _COMPUTED},
            status=v.status,
            has_receipt=bool(c.receipt_file_id),
            expense_category=v.expense_category,
        )


class WithdrawIn(BaseModel):
    version: int
