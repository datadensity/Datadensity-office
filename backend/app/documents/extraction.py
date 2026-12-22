"""What the AI reads out of a document (plan §5.4, §5.5).

The reader must return JSON matching `EXTRACTION_SCHEMA` (enforced by the AI
API's structured outputs) and the result is validated again by `Extraction`.

Design choices:
- Every value is a string, "" when the document doesn't show it. Amounts stay
  text so no float ever touches money; review.py parses them as Decimal.
- The reader names the fields it is unsure about in `uncertain_fields`; review
  turns those into "check this" flags for a person (plan §5.6).
- The reader proposes nothing and decides nothing: matching, arithmetic checks
  and record proposals are deterministic backend code.
"""

from enum import StrEnum
from typing import Annotated, Any, Protocol

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.finance.categories import EXPENSE_CATEGORIES

MAX_TEXT = 500
MAX_LINES = 100


class DocumentType(StrEnum):
    SALES_INVOICE = "sales_invoice"  # issued by this organisation to a customer
    PURCHASE_INVOICE = "purchase_invoice"  # a bill from a vendor
    EXPENSE_RECEIPT = "expense_receipt"  # proof of a purchase already paid
    PAYMENT_CONFIRMATION = "payment_confirmation"  # remittance advice, bank receipt
    CREDIT_NOTE = "credit_note"
    OTHER = "other"


def _clip(value: Any) -> Any:
    return value.strip()[:MAX_TEXT] if isinstance(value, str) else value


Text = Annotated[str, BeforeValidator(_clip)]


def _first_lines(value: Any) -> Any:
    return value[:MAX_LINES] if isinstance(value, list) else value


def _known_fields(value: Any) -> Any:
    return [v for v in value if v in FIELDS] if isinstance(value, list) else value


class ExtractedLine(BaseModel):
    model_config = ConfigDict(frozen=True)

    description: Text = ""
    quantity: Text = ""
    unit_price: Text = ""
    tax_rate: Text = ""  # percent
    amount: Text = ""  # the line total as printed


# The fields a reader may flag as uncertain, in document order.
FIELDS: tuple[str, ...] = (
    "document_type",
    "vendor_name",
    "vendor_tax_id",
    "vendor_email",
    "customer_name",
    "customer_tax_id",
    "customer_email",
    "document_number",
    "issue_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_total",
    "total",
    "line_items",
    "expense_category",
    "payment_method",
    "payment_reference",
    "payment_date",
    "amount_paid",
    "paid_document_number",
)


class Extraction(BaseModel):
    model_config = ConfigDict(frozen=True)

    document_type: DocumentType
    summary: Text = ""
    vendor_name: Text = ""
    vendor_tax_id: Text = ""
    vendor_email: Text = ""
    customer_name: Text = ""
    customer_tax_id: Text = ""
    customer_email: Text = ""
    document_number: Text = ""
    issue_date: Text = ""
    due_date: Text = ""
    currency: Text = ""
    subtotal: Text = ""
    tax_total: Text = ""
    total: Text = ""
    line_items: Annotated[list[ExtractedLine], BeforeValidator(_first_lines)] = Field(
        default_factory=list
    )
    expense_category: Text = ""
    payment_method: Text = ""
    payment_reference: Text = ""
    payment_date: Text = ""
    amount_paid: Text = ""
    paid_document_number: Text = ""
    uncertain_fields: Annotated[list[str], BeforeValidator(_known_fields)] = Field(
        default_factory=list
    )
    # Set by the reader adapter, not the model: which model produced this.
    model: str = ""


def _string(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


_AMOUNT = "Plain decimal number with '.' as the decimal point and no currency symbol or thousands separators, e.g. 1234.50. Empty if not shown."  # noqa: E501
_DATE = "ISO date YYYY-MM-DD. Empty if not shown."

EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "document_type": {"type": "string", "enum": [t.value for t in DocumentType]},
        "summary": _string("One short sentence: what this document is, from whom, for what."),
        "vendor_name": _string("The party that sold, billed or received the money."),
        "vendor_tax_id": _string("Vendor tax / VAT / GST number, as printed."),
        "vendor_email": _string("Vendor email address."),
        "customer_name": _string("The party that bought, was billed, or paid."),
        "customer_tax_id": _string("Customer tax / VAT / GST number, as printed."),
        "customer_email": _string("Customer email address."),
        "document_number": _string("Invoice, bill, receipt or credit note number."),
        "issue_date": _string(_DATE),
        "due_date": _string(_DATE),
        "currency": _string("ISO 4217 code, e.g. USD, EUR, INR. Infer from symbols if needed."),
        "subtotal": _string(f"Total before tax. {_AMOUNT}"),
        "tax_total": _string(f"Total tax. {_AMOUNT}"),
        "total": _string(f"Grand total including tax. {_AMOUNT}"),
        "line_items": {
            "type": "array",
            "description": "Each charged line, in order. Empty if the document has none.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "description": _string("What was charged."),
                    "quantity": _string(_AMOUNT),
                    "unit_price": _string(f"Price per unit before tax. {_AMOUNT}"),
                    "tax_rate": _string("Tax rate in percent, e.g. 18 for 18 %. Empty if none."),
                    "amount": _string(f"Line total as printed. {_AMOUNT}"),
                },
                "required": ["description", "quantity", "unit_price", "tax_rate", "amount"],
            },
        },
        "expense_category": {
            "type": "string",
            "enum": ["", *EXPENSE_CATEGORIES],
            "description": "Best expense category for a bill or receipt; empty otherwise.",
        },
        "payment_method": _string("How it was or should be paid (card, bank transfer, ...)."),
        "payment_reference": _string("Transaction, UTR or payment reference."),
        "payment_date": _string(f"When payment was made. {_DATE}"),
        "amount_paid": _string(f"Amount shown as paid. {_AMOUNT}"),
        "paid_document_number": _string(
            "For a payment confirmation: the invoice number the payment settles."
        ),
        "uncertain_fields": {
            "type": "array",
            "description": "Fields you could not read confidently or had to guess.",
            "items": {"type": "string", "enum": list(FIELDS)},
        },
    },
    "required": [
        "document_type",
        "summary",
        *(f for f in FIELDS if f not in {"document_type"}),
        "uncertain_fields",
    ],
}


class ReadError(Exception):
    """The document could not be read. `retryable` failures are tried again."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class DocumentReader(Protocol):
    async def read(
        self, content: bytes, mime_type: str, *, organization_name: str, base_currency: str
    ) -> Extraction:
        """Raises ReadError."""
        ...
