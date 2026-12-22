"""Validated input for the finance services. The API uses these as request bodies,
so the same rules apply whether a person, an import, or (Phase 6) the copilot
supplies the data."""

import re
from decimal import Decimal
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.finance.currency import is_currency
from app.finance.money import LineInput

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _currency(value: str) -> str:
    if not is_currency(value):
        raise ValueError("Unknown ISO 4217 currency code")
    return value


def _email(value: str) -> str:
    if not EMAIL_RE.match(value):
        raise ValueError("Not a valid email address")
    return value


def _text(max_length: int, min_length: int = 0) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)


Name = Annotated[str, _text(200, min_length=1)]
Description = Annotated[str, _text(500, min_length=1)]
ShortText = Annotated[str, _text(50)]  # phone, tax id, references, invoice numbers
LongText = Annotated[str, _text(2000)]  # notes, addresses
Currency = Annotated[str, StringConstraints(to_upper=True), AfterValidator(_currency)]
Email = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=254), AfterValidator(_email)
]
# Amounts: up to 14 integer digits; 4 decimals so unit prices like 0.0125 work.
Quantity = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=4)]
UnitPrice = Annotated[Decimal, Field(max_digits=18, decimal_places=4)]
TaxRate = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]
Amount = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=3)]


class InputModel(BaseModel):
    """Rejects unknown fields; treats blank optional strings as absent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="before")
    @classmethod
    def _blank_is_none(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {
                k: (None if isinstance(v, str) and not v.strip() else v) for k, v in data.items()
            }
        return data

    def values(self) -> dict[str, Any]:
        """The record fields, without request bookkeeping such as `version`."""
        return self.model_dump(exclude={"version"})


class VersionIn(InputModel):
    version: int = Field(description="The version you last read. Stale versions are rejected.")


class LineIn(InputModel):
    description: Description
    quantity: Quantity = Decimal(1)
    unit_price: UnitPrice
    tax_rate: TaxRate = Decimal(0)

    def to_line(self) -> LineInput:
        return LineInput(self.description, self.quantity, self.unit_price, self.tax_rate)


Lines = Annotated[list[LineIn], Field(min_length=1, max_length=200)]
