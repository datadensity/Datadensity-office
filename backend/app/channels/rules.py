"""Which messages and files the pipeline takes in, and how addresses compare.

Pure functions, so the rules are easy to read and test:

- Gmail: a mailbox holds much more than finance. Only messages with a
  document-like attachment, from a member, with finance words in the subject,
  or with an invoice or receipt in the body (D-056) are taken in to the Inbox.
  (Every new email is also kept in the mail memory for search, D-056.)
- Files: only what the document reader can read (PDF, JPEG, PNG) is filed.
- Instructions: only a member's text is read as an instruction. Anyone else's
  message can only bring documents (a vendor emailing a bill), never commands.
"""

import re

from app.documents.files import EXTENSIONS

FINANCE_WORDS = (
    "invoice",
    "bill",
    "receipt",
    "payment",
    "paid",
    "remittance",
    "statement",
    "purchase order",
    "credit note",
    "debit note",
    "refund",
    "reimburse",
    "expense",
    "quotation",
    "gst",
    "vat",
    "tax invoice",
)
_WORDS = re.compile(r"\b(" + "|".join(re.escape(w) for w in FINANCE_WORDS) + r")s?\b", re.I)

DOCUMENT_TYPES = frozenset(EXTENSIONS)
DOCUMENT_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg")


def is_document(file_name: str, mime_type: str) -> bool:
    """Worth downloading: a type the reader handles (the bytes are checked again)."""
    return mime_type.lower() in DOCUMENT_TYPES or file_name.lower().endswith(DOCUMENT_SUFFIXES)


def mentions_finance(text: str) -> bool:
    return bool(_WORDS.search(text))


# An invoice or receipt written in the email itself (order confirmations, SaaS
# receipts), often under a subject without finance words: "Your order #4411".
_BODY_WORDS = re.compile(
    r"\b(tax invoice|invoice|receipt|bill (?:no|number|amount|date)|amount (?:due|paid|payable)"
    r"|total (?:due|amount|payable)|grand total|order total|payment (?:received|successful)"
    r"|gstin|bill to|billed to)\b",
    re.I,
)
_MONEY = re.compile(
    r"(?:[₹$€£]|\b(?:rs\.?|inr|usd|eur|gbp|aed|sgd)(?![a-z]))\s?\d[\d,]*(?:\.\d{1,2})?"
    r"|\b\d[\d,]*(?:\.\d{1,2})?\s?(?:inr|usd|eur|gbp|rupees)\b",
    re.I,
)


def invoice_in_body(subject: str, text: str) -> bool:
    """An email whose own text reads like an invoice or receipt: invoice words and
    an amount with a currency. Such an email is filed as a PDF document (D-056)."""
    body = f"{subject}\n{text[:20_000]}"
    return bool(_BODY_WORDS.search(body)) and bool(_MONEY.search(body))


def gmail_relevant(*, subject: str, has_document: bool, from_member: bool, body: str = "") -> bool:
    return (
        has_document or from_member or mentions_finance(subject) or invoice_in_body(subject, body)
    )


def whatsapp_number(value: str) -> str:
    """Digits only, as WhatsApp reports senders: '+91 98765-43210' -> '919876543210'."""
    return re.sub(r"\D", "", value)


def valid_whatsapp_number(value: str) -> bool:
    digits = whatsapp_number(value)
    return 8 <= len(digits) <= 15 and not digits.startswith("0")


SLACK_MENTION = re.compile(r"<@[A-Z0-9]+>")


def clean_slack_text(text: str) -> str:
    """Drop the bot mention from '@Datadensity office record ...'."""
    return SLACK_MENTION.sub("", text).strip()
