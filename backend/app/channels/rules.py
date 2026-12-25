"""Which messages and files the pipeline takes in, and how addresses compare.

Pure functions, so the rules are easy to read and test:

- Gmail: a mailbox holds much more than finance. Only messages with a
  document-like attachment, from a member, or with finance words in the
  subject are taken in; the rest are never stored (privacy, D-030).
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


def gmail_relevant(*, subject: str, has_document: bool, from_member: bool) -> bool:
    return has_document or from_member or mentions_finance(subject)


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
