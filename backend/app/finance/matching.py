"""Customer and vendor matching (plan §4.5 "vendor and customer matching").

Deterministic and explainable: a candidate matches on tax id, email, or name
after normalisation, and the result says which. Fuzzy and AI-assisted matching
(Phase 5/6) build on top of this, and still show their reasons to a person.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

# Trailing words that don't distinguish one business from another.
_LEGAL_SUFFIXES = frozenset(
    """
    ab ag bv co company corp corporation gmbh inc incorporated limited llc llp ltd
    oy plc private pte pty pvt sa sarl sas spa srl
    """.split()
)
_NON_WORD = re.compile(r"[^\w\s]")


def normalise_name(name: str) -> str:
    """'Acme Pvt. Ltd.' and 'ACME' both become 'acme'."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = _NON_WORD.sub(" ", text.casefold().replace("&", " and "))
    words = text.split()
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def normalise_email(email: str | None) -> str:
    return (email or "").strip().casefold()


def normalise_tax_id(tax_id: str | None) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", tax_id or "").upper()


class MatchReason(StrEnum):
    TAX_ID = "tax_id"
    EMAIL = "email"
    NAME = "name"


@dataclass(frozen=True)
class ContactKeys:
    name: str
    email: str | None = None
    tax_id: str | None = None


def match_reasons(probe: ContactKeys, candidate: ContactKeys) -> list[MatchReason]:
    """Why `candidate` looks like the same business as `probe` (strongest first)."""
    reasons = []
    tax = normalise_tax_id(probe.tax_id)
    if tax and tax == normalise_tax_id(candidate.tax_id):
        reasons.append(MatchReason.TAX_ID)
    email = normalise_email(probe.email)
    if email and email == normalise_email(candidate.email):
        reasons.append(MatchReason.EMAIL)
    name = normalise_name(probe.name)
    if name and name == normalise_name(candidate.name):
        reasons.append(MatchReason.NAME)
    return reasons
