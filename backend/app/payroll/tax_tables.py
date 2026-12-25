"""Income-tax rates for salary TDS, one dated table per tax year (D-051).

New regime only. A Budget that changes the rates adds a table; old tables are
never edited, so a past month always recomputes to what was deducted then.

Sources (checked December 2026), recorded in docs/decisions.md D-051:
- Slabs, the 87A/156 rebate, surcharge and cess: incometax.gov.in help pages
  for AY 2026-27 (income of 2025-26).
- Tax year 2026-27 (Income-tax Act, 2025) keeps the same figures: secondary
  sources only. The CA confirms before relying on them.
"""

from dataclasses import dataclass
from decimal import Decimal

D = Decimal


@dataclass(frozen=True)
class Slab:
    upto: Decimal | None  # upper edge of the band; None: no limit
    rate: Decimal  # e.g. Decimal("0.05")


@dataclass(frozen=True)
class Surcharge:
    above: Decimal  # applies when taxable income is above this
    rate: Decimal


@dataclass(frozen=True)
class TaxTable:
    tax_year: int  # 2026 means 1 April 2026 to 31 March 2027
    label: str  # "2026-27"
    standard_deduction: Decimal
    slabs: tuple[Slab, ...]
    rebate_limit: Decimal  # rebate when taxable income is at most this
    rebate_max: Decimal
    surcharges: tuple[Surcharge, ...]  # ascending
    cess_rate: Decimal


_NEW_REGIME_SLABS = (
    Slab(D(400_000), D(0)),
    Slab(D(800_000), D("0.05")),
    Slab(D(1_200_000), D("0.10")),
    Slab(D(1_600_000), D("0.15")),
    Slab(D(2_000_000), D("0.20")),
    Slab(D(2_400_000), D("0.25")),
    Slab(None, D("0.30")),
)
_NEW_REGIME_SURCHARGE = (
    Surcharge(D(5_000_000), D("0.10")),
    Surcharge(D(10_000_000), D("0.15")),
    Surcharge(D(20_000_000), D("0.25")),  # the new regime's cap
)


def _new_regime(year: int) -> TaxTable:
    return TaxTable(
        tax_year=year,
        label=f"{year}-{(year + 1) % 100:02d}",
        standard_deduction=D(75_000),
        slabs=_NEW_REGIME_SLABS,
        rebate_limit=D(1_200_000),
        rebate_max=D(60_000),
        surcharges=_NEW_REGIME_SURCHARGE,
        cess_rate=D("0.04"),
    )


TAX_TABLES: dict[int, TaxTable] = {
    2025: _new_regime(2025),  # Finance Act 2025
    2026: _new_regime(2026),  # Budget 2026: unchanged (Income-tax Act, 2025)
}


class NoTaxTable(Exception):
    """No rates are recorded for this tax year yet."""


def table_for(tax_year: int) -> TaxTable:
    try:
        return TAX_TABLES[tax_year]
    except KeyError:
        raise NoTaxTable(
            f"Tax rates for {tax_year}-{(tax_year + 1) % 100:02d} "
            "are not in Datadensity office yet."
        ) from None
