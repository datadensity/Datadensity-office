"""What an instruction means (plan §6.1–6.3): intent, entities, query.

Like document extraction, every value is text and "" when the instruction
doesn't say it; amounts stay strings; the backend parses, resolves and checks
everything (drafts.py, queries.py).
"""

from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.finance.categories import EXPENSE_CATEGORIES

MAX_TEXT = 500
MAX_ITEMS = 50


class Intent(StrEnum):
    CREATE_INVOICE = "create_invoice"
    RECORD_EXPENSE = "record_expense"
    CREATE_CUSTOMER = "create_customer"
    CREATE_VENDOR = "create_vendor"
    UPDATE_INVOICE = "update_invoice"  # due date or notes of a draft
    RECORD_PAYMENT = "record_payment"  # a customer paid an invoice (D-047)
    FIND_RECORDS = "find_records"  # "show me invoice INV-00012", "Acme's invoices"
    QUESTION = "question"  # "how much do we owe vendors?"
    UNCLEAR = "unclear"  # not a finance instruction, or too vague to act on


COMMANDS = frozenset(
    {
        Intent.CREATE_INVOICE,
        Intent.RECORD_EXPENSE,
        Intent.CREATE_CUSTOMER,
        Intent.CREATE_VENDOR,
        Intent.UPDATE_INVOICE,
        Intent.RECORD_PAYMENT,
    }
)


class Topic(StrEnum):
    """The questions the backend can answer from records (plan §6.5)."""

    OVERDUE_INVOICES = "overdue_invoices"
    OUTSTANDING_INVOICES = "outstanding_invoices"  # approved/sent, not fully paid
    CUSTOMER_BALANCES = "customer_balances"  # who owes us, per customer
    OWED_TO_VENDORS = "owed_to_vendors"  # unpaid expenses, per vendor
    EXPENSES = "expenses"  # spending in a period
    REVENUE = "revenue"  # invoiced (and paid) in a period
    INVOICES = "invoices"  # find invoices by customer, number, status, period
    OVERVIEW = "overview"
    BANK_BALANCES = "bank_balances"  # how much is in each bank and cash account
    MAIL = "mail"  # search the company memory: email, chats, documents (D-056, D-058)
    NONE = "none"


def _clip(value: Any) -> Any:
    return value.strip()[:MAX_TEXT] if isinstance(value, str) else value


def _first_items(value: Any) -> Any:
    return value[:MAX_ITEMS] if isinstance(value, list) else value


Text = Annotated[str, BeforeValidator(_clip)]


class Item(BaseModel):
    model_config = ConfigDict(frozen=True)

    description: Text = ""
    quantity: Text = ""
    unit_price: Text = ""
    tax_rate: Text = ""


class Understanding(BaseModel):
    model_config = ConfigDict(frozen=True)

    intent: Intent
    customer_name: Text = ""
    vendor_name: Text = ""
    contact_email: Text = ""
    contact_phone: Text = ""
    contact_tax_id: Text = ""
    invoice_number: Text = ""
    description: Text = ""
    currency: Text = ""
    amount: Text = ""
    amount_includes_tax: Literal["yes", "no", "unknown"] = "unknown"
    tax_rate: Text = ""
    items: Annotated[list[Item], BeforeValidator(_first_items)] = Field(default_factory=list)
    date: Text = ""
    due_date: Text = ""
    due_in_days: Text = ""
    payment_terms_days: Text = ""
    expense_category: Text = ""
    payment_status: Literal["", "PAID", "UNPAID"] = ""
    bank_account: Text = ""  # "HDFC", "cash": where money arrived or was paid from
    topic: Topic = Topic.NONE
    invoice_status: Text = ""
    date_from: Text = ""
    date_to: Text = ""
    missing: Text = ""  # what to ask the person when the instruction is too vague
    # Mail search (topic mail, D-056)
    mail_search: Text = ""
    mail_kind: Literal[
        "", "invoice", "bill", "sales_invoice", "receipt", "payment", "credit_note", "any_document"
    ] = ""
    mail_from: Text = ""
    mail_source: Literal["", "email", "slack", "whatsapp", "document"] = ""
    amount_min: Text = ""
    amount_max: Text = ""


def _string(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


_AMOUNT = "Plain decimal number, '.' as decimal point, no symbols or separators. Expand words: 25k -> 25000, 2.5 lakh -> 250000. Empty if not given."  # noqa: E501
_DATE = "ISO date YYYY-MM-DD, resolved against today's date. Empty if not given."

UNDERSTANDING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "intent": {"type": "string", "enum": [i.value for i in Intent]},
        "customer_name": _string("Customer as the person wrote it."),
        "vendor_name": _string("Vendor / supplier as the person wrote it."),
        "contact_email": _string("Email for a new customer or vendor."),
        "contact_phone": _string("Phone for a new customer or vendor."),
        "contact_tax_id": _string("Tax / GST / VAT number for a new customer or vendor."),
        "invoice_number": _string("An invoice number mentioned, e.g. INV-00012."),
        "description": _string(
            "What is being invoiced or bought, or the new notes for an invoice update."
        ),
        "currency": _string("ISO 4217 code if stated or implied by a symbol (₹ INR, $ USD)."),
        "amount": _string(f"Single amount for the whole invoice or expense. {_AMOUNT}"),
        "amount_includes_tax": {
            "type": "string",
            "enum": ["yes", "no", "unknown"],
            "description": "Whether the amount already includes tax ('inclusive of GST').",
        },
        "tax_rate": _string("Tax percent if stated, e.g. 18 for '18% GST'. Empty if not."),
        "items": {
            "type": "array",
            "description": "Separate line items, only when the instruction lists several.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "description": _string("The item."),
                    "quantity": _string(_AMOUNT),
                    "unit_price": _string(f"Price per unit before tax. {_AMOUNT}"),
                    "tax_rate": _string("Tax percent, or empty."),
                },
                "required": ["description", "quantity", "unit_price", "tax_rate"],
            },
        },
        "date": _string(f"Invoice issue date or expense date. {_DATE}"),
        "due_date": _string(f"Explicit due date. {_DATE}"),
        "due_in_days": _string("'Due in 15 days' -> 15. Whole number, or empty."),
        "payment_terms_days": _string("Payment terms for a new contact, in days."),
        "expense_category": {"type": "string", "enum": ["", *EXPENSE_CATEGORIES]},
        "payment_status": {
            "type": "string",
            "enum": ["", "PAID", "UNPAID"],
            "description": "For an expense: already paid, or still to pay. Empty if unsaid.",
        },
        "bank_account": _string(
            "The bank or cash account money went into or came out of, as written: "
            "'HDFC', 'cash', 'ICICI current'. Empty if not said."
        ),
        "topic": {
            "type": "string",
            "enum": [t.value for t in Topic],
            "description": "For find_records and question: which records answer it.",
        },
        "invoice_status": {
            "type": "string",
            "enum": [
                "",
                "DRAFT",
                "PENDING_APPROVAL",
                "APPROVED",
                "SENT",
                "PARTIALLY_PAID",
                "PAID",
                "OVERDUE",
                "CANCELLED",
            ],
        },
        "date_from": _string(f"Start of the period asked about. {_DATE}"),
        "date_to": _string(f"End of the period asked about. {_DATE}"),
        "missing": _string(
            "If the intent is unclear or something essential is missing, one short question "
            "to ask the person. Otherwise empty."
        ),
        "mail_search": _string(
            "Topic mail only: what to look for in the emails, chats and documents, in a "
            "few words, followed by other words they might use for it (synonyms, the "
            "Hindi or English word, the product). Empty when only amounts, a kind, a "
            "person, a place or a period are asked."
        ),
        "mail_kind": {
            "type": "string",
            "enum": [
                "",
                "invoice",
                "bill",
                "sales_invoice",
                "receipt",
                "payment",
                "credit_note",
                "any_document",
            ],
            "description": "Topic mail only: the kind of document asked for, if any. "
            "invoice = any invoice (bills from vendors and invoices to customers); bill = "
            "vendor bills only; sales_invoice = invoices we sent. Empty when not asked.",
        },
        "mail_from": _string(
            "Topic mail only: the person or company it is from, or the Slack channel or "
            "WhatsApp chat it is in, as written (without #). Empty if not said."
        ),
        "mail_source": {
            "type": "string",
            "enum": ["", "email", "slack", "whatsapp", "document"],
            "description": "Topic mail only: where to look, only when the person says so "
            "('on Slack', 'in WhatsApp', 'in my mail'). document = files uploaded or sent "
            "in chats. Empty = everywhere.",
        },
        "amount_min": _string(f"Topic mail only: smallest amount asked for. {_AMOUNT}"),
        "amount_max": _string(f"Topic mail only: largest amount asked for. {_AMOUNT}"),
    },
}
UNDERSTANDING_SCHEMA["required"] = list(UNDERSTANDING_SCHEMA["properties"])


class CopilotUnavailable(Exception):
    """The model could not be reached or refused; nothing was done."""


class Turn(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Literal["user", "assistant"]
    text: Annotated[str, Field(max_length=4000)]


class CopilotModel(Protocol):
    async def understand(self, message: str, history: list[Turn], *, context: str) -> Understanding:
        """Raises CopilotUnavailable."""
        ...

    async def answer(self, question: str, findings: str, *, context: str) -> str:
        """Phrase an answer using only `findings`. Raises CopilotUnavailable."""
        ...
