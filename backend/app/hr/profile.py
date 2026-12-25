"""HR settings of an organisation (D-048): the policies a new employee accepts
in the onboarding form, who signs the joining letter, and how payslips split
the salary into components (D-051). Stored as JSON in
`organizations.hr_profile`, like the invoice details (D-043)."""

import hashlib
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

MAX_POLICIES = 20_000
DEFAULT_BASIC_PERCENT = 50
DEFAULT_HRA_PERCENT = 20


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _at_most(n: int):
    def check(value: str | None) -> str | None:
        if value is not None and len(value) > n:
            raise ValueError(f"At most {n} characters")
        return value

    return check


Short = Annotated[str | None, BeforeValidator(_blank_to_none), AfterValidator(_at_most(100))]
Policies = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_at_most(MAX_POLICIES))
]

# A starting template; the organisation reviews and edits it in Settings.
DEFAULT_POLICIES = (Path(__file__).parent / "assets" / "default_policies.txt").read_text(
    encoding="utf-8"
)


class HrProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policies: Policies = None  # None: DEFAULT_POLICIES
    signatory_name: Short = None  # None: the owner's name
    signatory_title: Short = None  # e.g. "Director"; None: "Authorised signatory"
    # Payslip components (D-051): Basic and HRA as a share of the month's
    # regular pay; Special allowance is the rest. None: the defaults.
    basic_percent: int | None = Field(default=None, ge=1, le=100)
    hra_percent: int | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def _split_fits(self) -> "HrProfile":
        if self.basic + self.hra > 100:
            raise ValueError("Basic and HRA together can be at most 100%")
        return self

    @property
    def basic(self) -> int:
        return DEFAULT_BASIC_PERCENT if self.basic_percent is None else self.basic_percent

    @property
    def hra(self) -> int:
        return DEFAULT_HRA_PERCENT if self.hra_percent is None else self.hra_percent

    @property
    def policies_text(self) -> str:
        return self.policies or DEFAULT_POLICIES


def hr_profile(raw: str | None) -> HrProfile:
    return HrProfile.model_validate_json(raw) if raw else HrProfile()


def policies_version(text: str) -> str:
    """A short fingerprint of the exact policies text someone accepted."""
    return hashlib.sha256(text.strip().encode()).hexdigest()[:12]
