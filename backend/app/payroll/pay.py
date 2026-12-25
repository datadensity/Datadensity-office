"""One employee's pay and TDS for one month (D-051). Pure arithmetic.

Pay = monthly gross x paid days / days in the month, plus one-off additions.
Paid days leave out days before joining, after the last working day, and
unpaid leave. TDS = (the year's projected tax - TDS deducted so far) / months
left including this one, in whole rupees, never below zero or above the pay.
"""

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.payroll.tax import ZERO, AnnualTax, annual_tax, rupees
from app.payroll.tax_tables import TaxTable


@dataclass(frozen=True)
class Month:
    year: int
    month: int

    @classmethod
    def parse(cls, text: str) -> "Month":
        """'2026-04' -> Month(2026, 4)."""
        y, m = text.split("-")
        month = cls(int(y), int(m))
        if not 1 <= month.month <= 12:
            raise ValueError("Not a month")
        return month

    @classmethod
    def of(cls, d: date) -> "Month":
        return cls(d.year, d.month)

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"

    @property
    def first(self) -> date:
        return date(self.year, self.month, 1)

    @property
    def days(self) -> int:
        return calendar.monthrange(self.year, self.month)[1]

    @property
    def last(self) -> date:
        return date(self.year, self.month, self.days)

    @property
    def label(self) -> str:
        return self.first.strftime("%B %Y")

    def next(self) -> "Month":
        return Month(self.year + 1, 1) if self.month == 12 else Month(self.year, self.month + 1)

    def previous(self) -> "Month":
        return Month(self.year - 1, 12) if self.month == 1 else Month(self.year, self.month - 1)

    @property
    def tax_year(self) -> int:
        """April to March: January 2027 is in tax year 2026."""
        return self.year if self.month >= 4 else self.year - 1

    def __lt__(self, other: "Month") -> bool:
        return (self.year, self.month) < (other.year, other.month)

    def __le__(self, other: "Month") -> bool:
        return (self.year, self.month) <= (other.year, other.month)


def tax_year_months(tax_year: int) -> list[Month]:
    return [Month(tax_year, m) for m in range(4, 13)] + [Month(tax_year + 1, m) for m in (1, 2, 3)]


def tds_due_date(m: Month) -> date:
    """TDS deducted in a month is deposited by the 7th of the next; March's by 30 April."""
    if m.month == 3:
        return date(m.year, 4, 30)
    n = m.next()
    return date(n.year, n.month, 7)


def employed_days(m: Month, joining: date | None, last_day: date | None) -> int:
    start = max(m.first, joining) if joining else m.first
    end = min(m.last, last_day) if last_day else m.last
    return max(0, (end - start).days + 1)


def regular_pay(monthly_gross: Decimal, m: Month, paid_days: Decimal) -> Decimal:
    if paid_days >= m.days:
        return rupees(monthly_gross)
    return rupees(monthly_gross * paid_days / m.days)


@dataclass(frozen=True)
class Components:
    basic: Decimal
    hra: Decimal
    special: Decimal


def split(regular: Decimal, basic_percent: Decimal, hra_percent: Decimal) -> Components:
    basic = rupees(regular * basic_percent / 100)
    hra = rupees(regular * hra_percent / 100)
    return Components(basic, hra, regular - basic - hra)


@dataclass(frozen=True)
class YearSoFar:
    """Salary and TDS of this tax year before this month: earlier runs plus
    the opening figures (another employer, or before Datadensity office)."""

    gross: Decimal = ZERO
    tds: Decimal = ZERO


def future_pay(monthly_gross: Decimal, m: Month, last_day: date | None) -> tuple[Decimal, int]:
    """Regular pay expected after `m` until March (or the last working day),
    and how many of those months have any pay."""
    total, months = ZERO, 0
    for later in tax_year_months(m.tax_year):
        if later <= m:
            continue
        days = employed_days(later, None, last_day)
        if days == 0:
            break
        total += regular_pay(monthly_gross, later, Decimal(days))
        months += 1
    return total, months


@dataclass(frozen=True)
class TdsWorking:
    projected_gross: Decimal  # the year's salary as projected this month
    tax: AnnualTax
    deducted_before: Decimal
    months_left: int  # including this one
    tds: Decimal  # what this month should hold


def monthly_tds(
    *,
    table: TaxTable,
    month: Month,
    this_month_gross: Decimal,
    monthly_gross: Decimal,
    last_day: date | None,
    so_far: YearSoFar,
) -> TdsWorking:
    future, future_months = future_pay(monthly_gross, month, last_day)
    projected = so_far.gross + this_month_gross + future
    tax = annual_tax(projected, table)
    months_left = 1 + future_months
    due = (tax.total - so_far.tds) / months_left
    tds = min(max(ZERO, rupees(due)), this_month_gross)
    return TdsWorking(projected, tax, so_far.tds, months_left, tds)
