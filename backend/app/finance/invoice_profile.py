"""What an organisation prints on its invoices: legal name, address, GSTIN,
contact and bank details (D-043). Stored once per organisation, in the platform
database next to the organisation's name.

Indian GSTINs start with the two-digit code of the state they are registered in,
so the state of a GSTIN (and from it an invoice's place of supply) is derived,
never typed.
"""

import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict

# GST state and union-territory codes (the first two digits of a GSTIN).
GST_STATES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "25": "Daman and Diu",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (before 2014)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}

# 2-digit state, PAN (5 letters, 4 digits, 1 letter), entity number, "Z", check character.
_GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_UPI = re.compile(r"^[\w.\-]{2,256}@[A-Za-z][A-Za-z0-9.\-]{1,63}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def state_of_gstin(gstin: str | None) -> str | None:
    """'Karnataka (29)' for a GSTIN registered in Karnataka; None if unknown."""
    if not gstin or len(gstin) < 2:
        return None
    code = gstin[:2]
    name = GST_STATES.get(code)
    return f"{name} ({code})" if name else None


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _upper(value: str | None) -> str | None:
    return value.upper().replace(" ", "") if value else value


def _matches(pattern: re.Pattern[str], what: str):
    def check(value: str | None) -> str | None:
        if value is not None and not pattern.match(value):
            raise ValueError(f"Not a valid {what}")
        return value

    return check


def _gstin(value: str | None) -> str | None:
    value = _matches(_GSTIN, "GSTIN (15 characters, e.g. 29ABCDE1234F1Z5)")(value)
    if value is not None and value[:2] not in GST_STATES:
        raise ValueError("GSTIN starts with an unknown state code")
    return value


def _text(max_length: int):
    def check(value: str | None) -> str | None:
        if value is not None and len(value) > max_length:
            raise ValueError(f"At most {max_length} characters")
        return value

    return check


Text = Annotated[str | None, BeforeValidator(_blank_to_none), AfterValidator(_text(200))]
LongText = Annotated[str | None, BeforeValidator(_blank_to_none), AfterValidator(_text(1000))]
Gstin = Annotated[
    str | None, BeforeValidator(_blank_to_none), AfterValidator(_upper), AfterValidator(_gstin)
]
Ifsc = Annotated[
    str | None,
    BeforeValidator(_blank_to_none),
    AfterValidator(_upper),
    AfterValidator(_matches(_IFSC, "IFSC (11 characters, e.g. HDFC0001234)")),
]
Upi = Annotated[
    str | None,
    BeforeValidator(_blank_to_none),
    AfterValidator(_matches(_UPI, "UPI ID (e.g. name@bank)")),
]
Email = Annotated[
    str | None,
    BeforeValidator(_blank_to_none),
    AfterValidator(_matches(_EMAIL, "email address")),
]


class InvoiceProfile(BaseModel):
    """Every field is optional: an invoice shows what is filled in."""

    model_config = ConfigDict(extra="forbid")

    legal_name: Text = None  # defaults to the organisation's name on the invoice
    address: LongText = None
    gstin: Gstin = None
    email: Email = None
    phone: Text = None
    bank_name: Text = None
    account_name: Text = None
    account_number: Text = None
    ifsc: Ifsc = None
    upi_id: Upi = None
    terms: LongText = None  # printed at the foot of every invoice

    @property
    def state(self) -> str | None:
        return state_of_gstin(self.gstin)

    @property
    def has_bank_details(self) -> bool:
        return any((self.bank_name, self.account_name, self.account_number, self.ifsc, self.upi_id))
