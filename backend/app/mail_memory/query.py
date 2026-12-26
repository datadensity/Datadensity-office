"""What a search of the company memory asks and finds (D-056, D-058). Pure data,
shared by the search service and the copilot."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.documents.extraction import DocumentType

KINDS: dict[str, tuple[str, ...]] = {
    "invoice": (DocumentType.PURCHASE_INVOICE.value, DocumentType.SALES_INVOICE.value),
    "bill": (DocumentType.PURCHASE_INVOICE.value,),
    "sales_invoice": (DocumentType.SALES_INVOICE.value,),
    "receipt": (DocumentType.EXPENSE_RECEIPT.value,),
    "payment": (DocumentType.PAYMENT_CONFIRMATION.value,),
    "credit_note": (DocumentType.CREDIT_NOTE.value,),
    "any_document": (),
}

SOURCES = ("email", "slack", "whatsapp", "document")


@dataclass(frozen=True)
class MailQuery:
    text: str = ""  # what to look for, with the copilot's other words for it
    kind: str = ""  # a KINDS key, or ""
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    currency: str = ""
    sender: str = ""
    date_from: date | None = None
    date_to: date | None = None
    source: str = ""  # one of SOURCES, or "" for all of them

    @property
    def structured(self) -> bool:
        return bool(self.kind) or self.amount_min is not None or self.amount_max is not None


@dataclass(frozen=True)
class MailHit:
    gmail_id: str
    thread_id: str
    mailbox: str
    sender: str
    subject: str
    received_at: datetime
    snippet: str = ""
    found_in: str = ""  # "email" or an attachment's name
    kind: str = ""
    counterparty: str = ""
    number: str = ""
    amount: Decimal | None = None
    currency: str = ""
    source: str = "email"
    place: str = ""  # Slack channel or WhatsApp chat
    link: str = ""  # opens the original; an email's is built from its ids
    excerpt: str = ""  # a longer part of the text, for phrasing the answer


@dataclass(frozen=True)
class MailFound:
    hits: list[MailHit]
    count: int
    how: str  # "facts" | "memory" | "gmail" | "none"
    notes: list[str] = field(default_factory=list)


class MailSearcher(Protocol):
    """services/mail_memory/search.py MailSearch."""

    async def search(self, org_id: UUID, q: MailQuery) -> MailFound: ...
