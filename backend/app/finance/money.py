"""Money arithmetic (plan §4.5). Decimal only, never float.

Rules (decisions.md D-019):
- Each line: subtotal = quantity × unit price, rounded to the currency's minor
  units; tax = subtotal × rate / 100, rounded; total = subtotal + tax.
- Document totals are the sums of the rounded line amounts, so the lines always
  add up exactly to the totals a customer sees.
- Rounding is half-up (commercial rounding), the convention on invoices.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.core.errors import DomainValidationError
from app.finance.currency import minor_units

ZERO = Decimal(0)
HUNDRED = Decimal(100)


def quantize(amount: Decimal, currency: str) -> Decimal:
    """Round to the currency's minor units, half-up. 10.005 USD -> 10.01."""
    return amount.quantize(Decimal(1).scaleb(-minor_units(currency)), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class LineInput:
    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal = ZERO  # percent, e.g. 18 for 18 %


@dataclass(frozen=True)
class LineAmounts:
    subtotal: Decimal
    tax: Decimal
    total: Decimal


@dataclass(frozen=True)
class Totals:
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal


def line_amounts(line: LineInput, currency: str) -> LineAmounts:
    subtotal = quantize(line.quantity * line.unit_price, currency)
    tax = quantize(subtotal * line.tax_rate / HUNDRED, currency)
    return LineAmounts(subtotal, tax, subtotal + tax)


def document_totals(lines: Sequence[LineAmounts], currency: str) -> Totals:
    subtotal = sum((line.subtotal for line in lines), ZERO)
    tax = sum((line.tax for line in lines), ZERO)
    # Sums of quantized values are already exact; quantize only fixes the exponent
    # (e.g. an empty document becomes 0.00, not 0).
    return Totals(
        quantize(subtotal, currency), quantize(tax, currency), quantize(subtotal + tax, currency)
    )


def validate_lines(lines: Sequence[LineInput]) -> None:
    """Business rules the request schema cannot express on its own."""
    if not lines:
        raise DomainValidationError("Add at least one line.")
    for i, line in enumerate(lines, start=1):
        if not line.description.strip():
            raise DomainValidationError(f"Line {i} needs a description.", details={"line": i})
        if line.quantity <= 0:
            raise DomainValidationError(
                f"Line {i}: quantity must be greater than zero.", details={"line": i}
            )
        if not ZERO <= line.tax_rate <= HUNDRED:
            raise DomainValidationError(
                f"Line {i}: tax rate must be between 0 and 100 %.", details={"line": i}
            )


def calculate(lines: Sequence[LineInput], currency: str) -> tuple[list[LineAmounts], Totals]:
    """Validate lines and compute every amount. Negative lines (discounts) are
    allowed, but the document total may not be negative."""
    validate_lines(lines)
    amounts = [line_amounts(line, currency) for line in lines]
    totals = document_totals(amounts, currency)
    if totals.total < 0:
        raise DomainValidationError("The total cannot be negative.")
    return amounts, totals
