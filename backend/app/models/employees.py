"""Employees: the HR register (D-048), with salary and exits (D-050).

Stored in the Employees tab. Secrets (the onboarding token, the portal PIN)
never go here: they live in the `employee_access` platform table. The full
Aadhaar number is never stored, only its last four digits.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from app.models.base import BaseRecord


class EmployeeStatus(StrEnum):
    INVITED = "INVITED"  # added by a manager; the onboarding form is not filled in yet
    ACTIVE = "ACTIVE"  # onboarded; "leaving" while last_working_day is set (D-050)
    EXITED = "EXITED"  # left: set by the relieving job on the last working day


class ExitReason(StrEnum):
    RESIGNED = "RESIGNED"
    TERMINATED = "TERMINATED"
    CONTRACT_ENDED = "CONTRACT_ENDED"
    RETIRED = "RETIRED"
    OTHER = "OTHER"


class Gender(StrEnum):
    FEMALE = "FEMALE"
    MALE = "MALE"
    OTHER = "OTHER"


class WelcomeStatus(StrEnum):
    """Where an email to the employee stands (welcome, relieving letter)."""

    PENDING = "PENDING"  # queued
    SENT = "SENT"
    FAILED = "FAILED"  # see the matching *_error; a manager can resend


class Employee(BaseRecord):
    # Logged in the AuditLog tab as changed, without their values.
    PRIVATE_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "date_of_birth",
            "father_or_spouse_name",
            "current_address",
            "permanent_address",
            "emergency_contact_name",
            "emergency_contact_relation",
            "emergency_contact_phone",
            "pan",
            "aadhaar_last4",
            "bank_account_name",
            "bank_account_number",
            "bank_ifsc",
            "phone",
            "email",
            "monthly_gross",
            "exit_note",
            "opening_gross",
            "opening_tds",
        }
    )

    status: EmployeeStatus = EmployeeStatus.INVITED
    employee_code: str  # "DDL-0001": unique, never reused
    name: str
    designation: str  # the role or job title, e.g. "Accountant"
    department: str | None = None
    joining_date: date | None = None
    # Set by a manager (D-050); the base for payroll (H4). Never typed by the employee.
    monthly_gross: Decimal | None = None

    # Filled in by the employee in the onboarding form.
    email: str | None = None  # personal email: the welcome email goes here
    phone: str | None = None
    date_of_birth: date | None = None
    gender: Gender | None = None
    blood_group: str | None = None
    father_or_spouse_name: str | None = None
    current_address: str | None = None
    permanent_address: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_relation: str | None = None
    emergency_contact_phone: str | None = None
    pan: str | None = None
    aadhaar_last4: str | None = None
    bank_account_name: str | None = None
    bank_account_number: str | None = None
    bank_ifsc: str | None = None

    # Drive file ids (the HR folder of this employee).
    drive_folder_id: str | None = None
    photo_file_id: str | None = None
    aadhaar_front_file_id: str | None = None
    aadhaar_back_file_id: str | None = None
    pan_file_id: str | None = None
    id_card_file_id: str | None = None
    joining_letter_file_id: str | None = None

    onboarded_at: datetime | None = None
    consent_at: datetime | None = None  # agreed to keep the data for employment records
    policies_accepted_at: datetime | None = None
    policies_version: str | None = None  # hash of the policies text they accepted
    welcome_status: WelcomeStatus | None = None
    welcome_sent_at: datetime | None = None
    welcome_error: str | None = None
    notes: str | None = None  # managers only

    # Offboarding (D-050). Recorded while ACTIVE; the employee is "leaving" until
    # the relieving job marks them EXITED on the last working day.
    exit_reason: ExitReason | None = None
    resignation_date: date | None = None  # when they resigned, if they did
    last_working_day: date | None = None
    exit_note: str | None = None  # managers only
    exit_recorded_at: datetime | None = None
    exited_at: datetime | None = None
    relieving_letter_file_id: str | None = None
    relieving_status: WelcomeStatus | None = None
    relieving_sent_at: datetime | None = None
    relieving_error: str | None = None

    # Payroll (D-051): salary and TDS earlier in `opening_tax_year`, before
    # Datadensity office ran payroll (another employer, or earlier months by hand).
    opening_tax_year: int | None = None
    opening_gross: Decimal | None = None
    opening_tds: Decimal | None = None
