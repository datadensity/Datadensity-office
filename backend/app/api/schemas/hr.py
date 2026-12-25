"""Response shapes for HR (D-048). Request bodies are the service inputs."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel

from app.hr.profile import HrProfile
from app.models.employees import EmployeeStatus, Gender, WelcomeStatus
from app.services.hr.employees import EmployeeView, HrSettings, NewLink
from app.services.hr.files import FIELD
from app.services.hr.inputs import EmployeeUpdate
from app.services.hr.onboarding import OnboardingInfo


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
