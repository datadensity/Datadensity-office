"""Validated input for HR (D-048). Field checks are in app/hr/rules.py."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, BeforeValidator, Field, model_validator

from app.hr import rules
from app.models.employees import ExitReason, Gender
from app.models.payroll import TdsMode
from app.models.reimbursements import REIMBURSEMENT_CATEGORIES
from app.services.finance.inputs import Email, InputModel

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _optional(check):
    """Run `check` only when a value was given (blank text arrives as None)."""

    def run(value):
        return None if value is None else check(value)

    return run


def _line(max_length: int):
    """One line of text: no line breaks or control characters (it may go into
    an email header or a file name)."""

    def check(value: str) -> str:
        value = re.sub(r"\s+", " ", value).strip()
        if _CONTROL.search(value):
            raise ValueError("Remove special characters")
        if not value:
            raise ValueError("Required")
        if len(value) > max_length:
            raise ValueError(f"At most {max_length} characters")
        return value

    return check


def _block(max_length: int):
    def check(value: str) -> str:
        value = value.replace("\r\n", "\n").strip()
        if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value):
            raise ValueError("Remove special characters")
        if len(value) > max_length:
            raise ValueError(f"At most {max_length} characters")
        return value

    return check


def _ifsc(value: str) -> str:
    value = value.replace(" ", "").upper()
    if not _IFSC.match(value):
        raise ValueError("Not a valid IFSC code (e.g. HDFC0001234)")
    return value


def _account_number(value: str) -> str:
    value = re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"[0-9]{6,18}", value):
        raise ValueError("A bank account number has 6 to 18 digits")
    return value


Line = Annotated[str, AfterValidator(_line(200))]
ShortLine = Annotated[str, AfterValidator(_line(100))]
OptLine = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_line(200)))
]
OptShort = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_line(100)))
]
Address = Annotated[str, AfterValidator(_block(500))]
OptAddress = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_block(500)))
]
Notes = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_block(2000)))
]
Mobile = Annotated[str, AfterValidator(rules.mobile)]
OptMobile = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(rules.mobile))
]
Pan = Annotated[str, AfterValidator(rules.pan)]
OptPan = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(rules.pan))
]
BloodGroup = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(rules.blood_group))
]
Ifsc = Annotated[str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_ifsc))]
AccountNumber = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_account_number))
]
OptEmail = Annotated[Email | None, BeforeValidator(_blank_to_none)]

MAX_MONTHLY_GROSS = 10_000_000  # 1 crore a month: anything above is a typo
Salary = Annotated[Decimal, Field(gt=0, le=MAX_MONTHLY_GROSS, max_digits=10, decimal_places=2)]


class EmployeeCreate(InputModel):
    """What a manager enters to start onboarding."""

    name: Line
    designation: ShortLine
    department: OptShort = None
    joining_date: date | None = None
    monthly_gross: Salary  # D-050
    email: Email  # where the onboarding link is emailed (D-053)


class _Bank(InputModel):
    bank_account_name: OptLine = None
    bank_account_number: AccountNumber = None
    bank_ifsc: Ifsc = None

    @model_validator(mode="after")
    def _bank_complete(self) -> Self:
        given = [self.bank_account_name, self.bank_account_number, self.bank_ifsc]
        if any(given) and not (self.bank_account_number and self.bank_ifsc):
            raise ValueError("Give both the account number and the IFSC, or leave bank details out")
        return self


class EmployeeUpdate(_Bank):
    """Everything a manager may correct. The Aadhaar number can't be edited:
    only its last four digits are kept."""

    name: Line
    designation: ShortLine
    department: OptShort = None
    joining_date: date | None = None
    email: OptEmail = None
    phone: OptMobile = None
    date_of_birth: date | None = None
    gender: Gender | None = None
    blood_group: BloodGroup = None
    father_or_spouse_name: OptLine = None
    current_address: OptAddress = None
    permanent_address: OptAddress = None
    emergency_contact_name: OptLine = None
    emergency_contact_relation: OptShort = None
    emergency_contact_phone: OptMobile = None
    pan: OptPan = None
    notes: Notes = None
    monthly_gross: Salary | None = None


class OnboardingForm(_Bank):
    """What the new employee fills in at /join/<token>."""

    email: Email
    phone: Mobile
    date_of_birth: date
    gender: Gender
    blood_group: BloodGroup = None
    father_or_spouse_name: OptLine = None
    current_address: Address = Field(min_length=10)
    permanent_address: OptAddress = None  # None: same as current
    emergency_contact_name: Line
    emergency_contact_relation: ShortLine
    emergency_contact_phone: Mobile
    pan: Pan
    aadhaar_number: Annotated[str, AfterValidator(rules.aadhaar_last4)]  # becomes the last 4
    pin: Annotated[str, AfterValidator(rules.pin)]
    consent: bool
    accept_policies: bool
    policies_version: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _agreed(self) -> Self:
        if not self.consent:
            raise ValueError("Agree to the company keeping your details to continue")
        if not self.accept_policies:
            raise ValueError("Read and accept the company policies to continue")
        if self.emergency_contact_phone == self.phone:
            raise ValueError("The emergency contact needs a number other than your own")
        return self


# --- Reimbursements (D-049) ------------------------------------------------------------

MAX_CLAIM = Decimal("1000000")  # ten lakh: anything bigger is not a reimbursement


def _category_key(value: str) -> str:
    if value not in REIMBURSEMENT_CATEGORIES:
        raise ValueError("Choose a category from the list")
    return value


def _at_least(n: int, what: str):
    def check(value: str) -> str:
        if len(value) < n:
            raise ValueError(f"Describe {what} in a few more words")
        return value

    return check


class ClaimInput(InputModel):
    """What an employee enters in the portal. Without a receipt, the reason
    there is none is required (checked by the service, which sees the file)."""

    expense_date: date
    category: Annotated[str, AfterValidator(_category_key)]
    description: Annotated[str, AfterValidator(_block(500)), AfterValidator(_at_least(5, "it"))]
    amount: Annotated[Decimal, Field(gt=0, le=MAX_CLAIM, max_digits=9, decimal_places=2)]
    no_receipt_reason: Annotated[
        str | None,
        BeforeValidator(_blank_to_none),
        AfterValidator(_optional(_block(500))),
    ] = None


class ExitInput(InputModel):
    """An owner or admin records that an employee is leaving (D-050)."""

    version: int
    reason: ExitReason
    last_working_day: date
    resignation_date: date | None = None  # used when the reason is RESIGNED
    note: Notes = None


class VersionInput(InputModel):
    version: int


class ApproveInput(InputModel):
    version: int
    note: Notes = None
    # The expense category it is booked under; omit for the usual one.
    expense_category: str | None = None


class RejectInput(InputModel):
    version: int
    note: Annotated[str, AfterValidator(_block(2000)), AfterValidator(_at_least(3, "the reason"))]


class PayInput(InputModel):
    version: int
    account_id: UUID | None = None  # omit for the default bank or cash account
    payment_date: date | None = None  # omit for today
    # UTR or cheque number; at most 50, like an expense payment's reference.
    reference: Annotated[
        str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_line(50)))
    ] = None


# --- Payroll (D-051) -----------------------------------------------------------------------

MAX_ADDITION = Decimal("10000000")  # one crore


def _month(value: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        raise ValueError("A month like 2026-04")
    return value


def _half_days(value: Decimal) -> Decimal:
    if (value * 2) % 1 != 0:
        raise ValueError("Whole or half days only")
    return value


Reason = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional(_block(500)))
]
Rupees = Annotated[Decimal, Field(ge=0, le=MAX_ADDITION, max_digits=12, decimal_places=2)]


class NewRunInput(InputModel):
    month: Annotated[str, AfterValidator(_month)]


class AdditionInput(InputModel):
    label: Annotated[str, AfterValidator(_line(100))]
    amount: Annotated[Decimal, Field(gt=0, le=MAX_ADDITION, max_digits=12, decimal_places=2)]


class PayslipInput(InputModel):
    """What HR changes on one payslip of a draft run."""

    version: int
    unpaid_days: Annotated[Decimal, Field(ge=0, le=31), AfterValidator(_half_days)] = Decimal(0)
    additions: Annotated[list[AdditionInput], Field(max_length=10)] = []
    tds_mode: TdsMode = TdsMode.AUTO
    tds_amount: Rupees | None = None  # for CUSTOM
    tds_reason: Reason = None  # required for CUSTOM and SKIP

    @model_validator(mode="after")
    def _tds_decision(self) -> Self:
        if self.tds_mode == TdsMode.CUSTOM and self.tds_amount is None:
            raise ValueError("Enter the TDS amount to hold")
        if self.tds_mode != TdsMode.AUTO and (not self.tds_reason or len(self.tds_reason) < 5):
            raise ValueError("Say in a few words why TDS differs from what was worked out")
        return self


class RunApproveInput(InputModel):
    version: int
    note: Notes = None


class ChallanInput(InputModel):
    """The TDS deposit, from the challan counterfoil."""

    version: int
    bsr_code: Annotated[str, Field(pattern=r"^\d{7}$")]
    challan_serial: Annotated[str, Field(pattern=r"^\d{5}$")]
    deposit_date: date
    amount: Annotated[
        Decimal, Field(gt=0, le=Decimal("100000000"), max_digits=12, decimal_places=2)
    ]
    account_id: UUID | None = None  # the account it was paid from; omit for the default


class OpeningInput(InputModel):
    """Salary and TDS earlier in a tax year, before Datadensity office ran payroll."""

    version: int
    tax_year: Annotated[int, Field(ge=2020, le=2100)]
    gross: Rupees
    tds: Rupees

    @model_validator(mode="after")
    def _tds_within(self) -> Self:
        if self.tds > self.gross:
            raise ValueError("TDS can't be more than the salary it was deducted from")
        return self
