"""Payroll runs and payslips (D-051).

One run per month, in order. DRAFT (HR enters unpaid leave, one-off additions
and TDS decisions) -> APPROVED (two approved expenses are booked: net pay to
staff, and the TDS owed to the government) -> PAID (the net-pay expense is
paid from an account; payslips are emailed). The TDS challan is recorded on
the run once deposited, which pays the TDS expense.

Every payslip says whether TDS was held that month (D-051):
HELD (an amount was deducted), NIL (no tax due, nothing to hold) or NOT_HELD
(tax was due but a manager chose not to deduct it, with a reason). Tax not
held is picked up in later months, because each month recomputes the year.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.base import BaseRecord


class PayrollStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    PAID = "PAID"


class TdsMode(StrEnum):
    """What the manager decided for this month's TDS."""

    AUTO = "AUTO"  # hold what Datadensity office worked out
    CUSTOM = "CUSTOM"  # hold a different amount (reason required)
    SKIP = "SKIP"  # hold nothing this month (reason required)


class TdsStatus(StrEnum):
    HELD = "HELD"
    NIL = "NIL"
    NOT_HELD = "NOT_HELD"


class PayAddition(BaseModel):
    """A one-off amount added to this month's pay (bonus, arrears, incentive)."""

    model_config = ConfigDict(frozen=True)

    label: str
    amount: Decimal


class PayrollRun(BaseRecord):
    status: PayrollStatus = PayrollStatus.DRAFT
    month: str  # "2026-04"
    tax_year: int  # 2026 = April 2026 to March 2027
    employee_count: int = 0
    total_gross: Decimal = Decimal(0)
    total_tds: Decimal = Decimal(0)
    total_net: Decimal = Decimal(0)
    currency: str
    tds_due_date: date
    approved_at: datetime | None = None
    approved_by: str | None = None
    salary_expense_id: UUID | None = None  # net pay owed to staff
    tds_expense_id: UUID | None = None  # TDS owed to the government; None when nil
    paid_at: datetime | None = None
    payment_reference: str | None = None
    # The TDS deposit (challan), recorded after paying the government.
    challan_bsr_code: str | None = None  # 7 digits: the bank branch
    challan_serial: str | None = None  # 5 digits
    challan_date: date | None = None
    challan_amount: Decimal | None = None
    challan_recorded_at: datetime | None = None
    note: str | None = None


class Payslip(BaseRecord):
    PRIVATE_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "monthly_gross",
            "basic",
            "hra",
            "special",
            "additions",
            "gross",
            "tds",
            "tds_computed",
            "net",
            "ytd_gross",
            "ytd_tds",
            "projected_annual_gross",
            "projected_annual_tax",
            "tds_reason",
        }
    )

    run_id: UUID
    month: str
    employee_id: UUID
    employee_code: str
    employee_name: str
    designation: str | None = None
    pan: str | None = None  # shown on the payslip
    monthly_gross: Decimal  # the employee's monthly gross when worked out
    days_in_month: int
    employed_days: int  # days on the rolls this month
    unpaid_days: Decimal = Decimal(0)
    paid_days: Decimal
    basic: Decimal
    hra: Decimal
    special: Decimal
    additions: list[PayAddition] = []
    gross: Decimal  # regular pay + additions
    tds_computed: Decimal  # what Datadensity office worked out
    tds_mode: TdsMode = TdsMode.AUTO
    tds_reason: str | None = None  # required for CUSTOM and SKIP
    tds: Decimal  # what is actually held
    tds_status: TdsStatus
    net: Decimal  # gross - tds
    # This tax year, including this month (and the opening figures).
    ytd_gross: Decimal
    ytd_tds: Decimal
    projected_annual_gross: Decimal
    projected_annual_tax: Decimal
    months_left: int  # in the tax year, including this one
    tax_table: str  # "2026-27"
    payslip_file_id: str | None = None  # Drive, the employee's HR folder
    email_status: str | None = None  # PENDING / SENT / FAILED
    email_error: str | None = None
    emailed_at: datetime | None = None
