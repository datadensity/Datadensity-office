"""A year's income tax on salary under the new regime (D-051)."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.payroll.tax_tables import TaxTable

ZERO = Decimal(0)


def rupees(amount: Decimal) -> Decimal:
    """Whole rupees, halves up."""
    return amount.quantize(Decimal(1), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class AnnualTax:
    gross: Decimal  # salary for the year
    taxable: Decimal  # after the standard deduction
    slab_tax: Decimal
    rebate: Decimal  # including marginal relief above the rebate limit
    surcharge: Decimal  # after marginal relief
    cess: Decimal
    total: Decimal  # whole rupees


def slab_tax(taxable: Decimal, t: TaxTable) -> Decimal:
    tax, lower = ZERO, ZERO
    for s in t.slabs:
        top = taxable if s.upto is None else min(taxable, s.upto)
        if top > lower:
            tax += (top - lower) * s.rate
        if s.upto is None or taxable <= s.upto:
            break
        lower = s.upto
    return tax


def _after_rebate(taxable: Decimal, tax: Decimal, t: TaxTable) -> Decimal:
    if taxable <= t.rebate_limit:
        return max(ZERO, tax - t.rebate_max)
    # Marginal relief: tax may not exceed the income above the rebate limit.
    return min(tax, taxable - t.rebate_limit)


def _surcharge(taxable: Decimal, tax_of, t: TaxTable) -> Decimal:
    """Surcharge with marginal relief: tax + surcharge may not exceed the tax at
    the threshold (with its lower surcharge) plus the income above it."""
    applicable = [s for s in t.surcharges if taxable > s.above]
    if not applicable:
        return ZERO
    top = applicable[-1]
    base = tax_of(taxable)
    plain = base * top.rate
    lower_rate = applicable[-2].rate if len(applicable) > 1 else ZERO
    at_threshold = tax_of(top.above)
    cap = at_threshold * (1 + lower_rate) + (taxable - top.above)
    return max(ZERO, min(plain, cap - base))


def annual_tax(gross: Decimal, t: TaxTable) -> AnnualTax:
    gross = max(ZERO, gross)
    taxable = max(ZERO, gross - t.standard_deduction)

    def tax_of(income: Decimal) -> Decimal:
        return _after_rebate(income, slab_tax(income, t), t)

    raw = slab_tax(taxable, t)
    after = tax_of(taxable)
    surcharge = _surcharge(taxable, tax_of, t)
    cess = (after + surcharge) * t.cess_rate
    return AnnualTax(
        gross=gross,
        taxable=taxable,
        slab_tax=raw,
        rebate=raw - after,
        surcharge=surcharge,
        cess=cess,
        total=rupees(after + surcharge + cess),
    )
