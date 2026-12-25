"""Checks on what employees and managers enter (D-048). Pure functions.

Each check returns the cleaned value or raises ValueError with a message a
person can act on; the input models turn that into a field error.
"""

import re
import unicodedata
from datetime import date

PREFIX_LENGTH = 3

# Verhoeff tables (the checksum UIDAI uses for Aadhaar numbers).
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)

_PAN = re.compile(r"^[A-Z]{3}P[A-Z][0-9]{4}[A-Z]$")
_PAN_ANY = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_MOBILE = re.compile(r"^[6-9][0-9]{9}$")
_CODE = re.compile(r"^([A-Z]{3})-([0-9]{4,})$")
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


def verhoeff_valid(digits: str) -> bool:
    check = 0
    for i, ch in enumerate(reversed(digits)):
        check = _D[check][_P[i % 8][int(ch)]]
    return check == 0


def aadhaar_last4(value: str) -> str:
    """Checks a 12-digit Aadhaar number and returns only its last four digits:
    the full number is never kept."""
    digits = re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"[0-9]{12}", digits):
        raise ValueError("An Aadhaar number has 12 digits.")
    if digits[0] in "01":
        raise ValueError("An Aadhaar number doesn't start with 0 or 1. Check it again.")
    if not verhoeff_valid(digits):
        raise ValueError("This Aadhaar number isn't valid. Check for a mistyped digit.")
    return digits[-4:]


def pan(value: str) -> str:
    """An individual's PAN: AAAPA9999A, the fourth letter P."""
    cleaned = re.sub(r"\s", "", value).upper()
    if not _PAN_ANY.match(cleaned):
        raise ValueError("A PAN looks like ABCPE1234F: 5 letters, 4 digits, 1 letter.")
    if not _PAN.match(cleaned):
        raise ValueError("This isn't a personal PAN: the 4th letter of a person's PAN is P.")
    return cleaned


def mobile(value: str) -> str:
    """An Indian mobile number, stored as +91XXXXXXXXXX."""
    digits = re.sub(r"[\s()-]", "", value)
    if digits.startswith("+91"):
        digits = digits[3:]
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if not _MOBILE.match(digits):
        raise ValueError("Enter a 10-digit Indian mobile number, e.g. 98765 43210.")
    return f"+91{digits}"


def blood_group(value: str) -> str:
    cleaned = value.strip().upper().replace(" ", "").replace("VE", "")
    cleaned = cleaned.replace("POSITIVE", "+").replace("NEGATIVE", "-")
    if cleaned not in BLOOD_GROUPS:
        raise ValueError(f"Choose one of {', '.join(BLOOD_GROUPS)}.")
    return cleaned


def date_of_birth(value: date, today: date) -> date:
    age = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
    if value >= today:
        raise ValueError("The date of birth must be in the past.")
    if age < 14:
        raise ValueError("Employees must be at least 14 years old.")
    if age > 100:
        raise ValueError("Check the year of birth.")
    return value


def pin(value: str) -> str:
    """A 6-digit portal PIN that isn't trivially guessed."""
    if not re.fullmatch(r"[0-9]{6}", value):
        raise ValueError("The PIN must be exactly 6 digits.")
    if len(set(value)) == 1:
        raise ValueError("Choose a PIN that isn't one digit repeated.")
    steps = {int(b) - int(a) for a, b in zip(value, value[1:], strict=False)}
    if steps in ({1}, {-1}):
        raise ValueError("Choose a PIN that isn't a run like 123456.")
    return value


def employee_prefix(organization_name: str, taken: set[str]) -> str:
    """Three capital letters for the organisation's employee codes, unique
    across organisations: 'Data Density Labs' -> 'DDL'; if taken, 'DDA', ..."""
    ascii_name = unicodedata.normalize("NFKD", organization_name).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z]+", ascii_name.upper())
    letters = "".join(words)
    initials = "".join(w[0] for w in words)
    candidates: list[str] = []
    if len(initials) >= PREFIX_LENGTH:
        candidates.append(initials[:PREFIX_LENGTH])
    if len(letters) >= PREFIX_LENGTH:
        candidates.append(letters[:PREFIX_LENGTH])
    stem = (initials or letters or "EMP")[:2].ljust(2, "X")
    candidates += [stem + chr(c) for c in range(ord("A"), ord("Z") + 1)]
    candidates += [
        stem[0] + chr(a) + chr(b)
        for a in range(ord("A"), ord("Z") + 1)
        for b in range(ord("A"), ord("Z") + 1)
    ]
    for candidate in candidates:
        if candidate not in taken:
            return candidate
    raise RuntimeError("No employee code prefix left")  # 26*26+ taken: not reachable


def employee_code(prefix: str, existing: list[str]) -> str:
    """The next code for the organisation: PREFIX-0001, PREFIX-0002, ...
    Numbers are never reused, so the highest one decides."""
    highest = 0
    for code in existing:
        m = _CODE.match(code)
        if m and m.group(1) == prefix:
            highest = max(highest, int(m.group(2)))
    return f"{prefix}-{highest + 1:04d}"


def normalize_code(value: str) -> str:
    """What someone typed at the portal: ' ddl-1 ' -> 'DDL-0001'."""
    cleaned = re.sub(r"\s", "", value).upper()
    m = re.fullmatch(r"([A-Z]{3})-?([0-9]{1,6})", cleaned)
    if not m:
        return cleaned
    return f"{m.group(1)}-{int(m.group(2)):04d}"
