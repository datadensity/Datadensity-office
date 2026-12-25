"""HR settings of an organisation (D-048): the policies a new employee accepts
in the onboarding form, and who signs the joining letter. Stored as JSON in
`organizations.hr_profile`, like the invoice details (D-043)."""

import hashlib
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict

MAX_POLICIES = 20_000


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

    @property
    def policies_text(self) -> str:
        return self.policies or DEFAULT_POLICIES


def hr_profile(raw: str | None) -> HrProfile:
    return HrProfile.model_validate_json(raw) if raw else HrProfile()


def policies_version(text: str) -> str:
    """A short fingerprint of the exact policies text someone accepted."""
    return hashlib.sha256(text.strip().encode()).hexdigest()[:12]
