"""The E-ID card, joining letter and relieving letter (D-050) of one employee,
from the stored records (D-048). Used by the jobs and by the downloads, so
they always show the same, current details."""

from dataclasses import dataclass
from datetime import date

from app.db.models import Organization
from app.hr import id_card, joining_letter, relieving_letter
from app.hr.profile import HrProfile, hr_profile
from app.models.employees import Employee
from app.services.organization_service import invoice_profile

MAX_PHOTO_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True)
class Signatory:
    name: str
    title: str


def signatory(profile: HrProfile, owner_name: str | None, organization: str) -> Signatory:
    return Signatory(
        name=profile.signatory_name or owner_name or organization,
        title=profile.signatory_title or "Authorised signatory",
    )


def legal_name(org: Organization) -> str:
    return invoice_profile(org).legal_name or org.name


def card_details(org: Organization, e: Employee) -> id_card.CardDetails:
    return id_card.CardDetails(
        organization=legal_name(org),
        name=e.name,
        designation=e.designation,
        employee_code=e.employee_code,
        department=e.department,
        joining_date=e.joining_date,
        blood_group=e.blood_group,
        emergency_phone=e.emergency_contact_phone,
    )


def letter_details(
    org: Organization, e: Employee, owner_name: str | None, *, issued_on
) -> joining_letter.LetterDetails:
    inv = invoice_profile(org)
    hr = hr_profile(org.hr_profile)
    sign = signatory(hr, owner_name, legal_name(org))
    return joining_letter.LetterDetails(
        organization=legal_name(org),
        address=inv.address,
        gstin=inv.gstin,
        email=inv.email,
        phone=inv.phone,
        employee_name=e.name,
        employee_address=e.current_address,
        designation=e.designation,
        department=e.department,
        employee_code=e.employee_code,
        joining_date=e.joining_date,
        issued_on=issued_on,
        signatory_name=sign.name,
        signatory_title=sign.title,
        policies=hr.policies_text,
        policies_accepted_at=e.policies_accepted_at,
        policies_version=e.policies_version,
        timezone=org.timezone,
        monthly_gross=e.monthly_gross,
        currency=org.base_currency,
    )


def relieving_details(
    org: Organization, e: Employee, owner_name: str | None
) -> relieving_letter.RelievingDetails:
    """Needs a recorded exit (reason and last working day). Dated the last working day."""
    if e.exit_reason is None or e.last_working_day is None:
        raise ValueError("No exit recorded")
    inv = invoice_profile(org)
    sign = signatory(hr_profile(org.hr_profile), owner_name, legal_name(org))
    joined: date | None = e.joining_date or (e.onboarded_at.date() if e.onboarded_at else None)
    return relieving_letter.RelievingDetails(
        organization=legal_name(org),
        address=inv.address,
        gstin=inv.gstin,
        email=inv.email,
        phone=inv.phone,
        employee_name=e.name,
        employee_address=e.current_address,
        employee_code=e.employee_code,
        designation=e.designation,
        department=e.department,
        joined_on=joined,
        last_working_day=e.last_working_day,
        reason=e.exit_reason,
        resignation_date=e.resignation_date,
        issued_on=e.last_working_day,
        signatory_name=sign.name,
        signatory_title=sign.title,
    )
