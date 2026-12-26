"""The copilot's mail questions (D-056): from its reading to a mail search, and
from the emails found to the table under the answer. Pure."""

from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from app.copilot.queries import Column, QueryResult, Row
from app.copilot.understanding import Topic, Understanding
from app.documents.extraction import DocumentType
from app.documents.review import parse_date
from app.mail_memory.query import MailFound, MailHit, MailQuery

KIND_LABEL = {
    DocumentType.PURCHASE_INVOICE.value: "Bill",
    DocumentType.SALES_INVOICE.value: "Invoice",
    DocumentType.EXPENSE_RECEIPT.value: "Receipt",
    DocumentType.PAYMENT_CONFIRMATION.value: "Payment",
    DocumentType.CREDIT_NOTE.value: "Credit note",
    DocumentType.OTHER.value: "Document",
}


def _decimal(text: str, what: str, notes: list[str]) -> Decimal | None:
    if not text.strip():
        return None
    try:
        return Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        notes.append(f"Ignored the {what} '{text}': not a number.")
        return None


def _date(text: str, what: str, notes: list[str]):
    try:
        return parse_date(text)
    except ValueError:
        notes.append(f"Ignored the {what} '{text}': not a date.")
        return None


def mail_query(u: Understanding, base_currency: str) -> tuple[MailQuery, list[str]]:
    notes: list[str] = []
    low = _decimal(u.amount_min, "smallest amount", notes)
    high = _decimal(u.amount_max, "largest amount", notes)
    currency = u.currency.strip().upper()
    if (low is not None or high is not None) and not currency:
        currency = base_currency  # amounts in different currencies are never compared
        notes.append(f"Amounts are in {currency}.")
    q = MailQuery(
        text=u.mail_search or u.description,
        kind=u.mail_kind,
        amount_min=low,
        amount_max=high,
        currency=currency if (low is not None or high is not None or u.mail_kind) else "",
        sender=u.mail_from or u.vendor_name or u.customer_name,
        date_from=_date(u.date_from, "start date", notes),
        date_to=_date(u.date_to, "end date", notes),
    )
    return q, notes


def gmail_link(hit: MailHit) -> str:
    """Opens the conversation in Gmail, in the connected mailbox's account."""
    who = f"?authuser={quote(hit.mailbox)}" if hit.mailbox else ""
    return f"https://mail.google.com/mail/{who}#all/{hit.thread_id or hit.gmail_id}"


def mail_result(found: MailFound, q: MailQuery, notes: list[str]) -> QueryResult:
    facts = found.how == "facts"
    columns = [
        Column("subject", "Email"),
        Column("received", "Received", "date"),
        Column("sender", "From"),
    ]
    if facts:
        columns += [
            Column("kind", "Found"),
            Column("counterparty", "Party"),
            Column("number", "Number"),
            Column("amount", "Amount", "money"),
        ]
    else:
        columns += [Column("snippet", "What it says"), Column("found_in", "In")]
    rows = [
        Row(
            cells={
                "subject": h.subject or "(no subject)",
                "received": h.received_at.date().isoformat(),
                "sender": h.sender,
                "kind": KIND_LABEL.get(h.kind, h.kind),
                "counterparty": h.counterparty,
                "number": h.number,
                "amount": "" if h.amount is None else str(h.amount),
                "currency": h.currency,
                "snippet": h.snippet,
                "found_in": "" if h.found_in == "email" else h.found_in,
            },
            href=gmail_link(h),
        )
        for h in found.hits
    ]
    title = "Documents in your email" if facts else "Emails"
    if not found.hits:
        empty = (
            "No emailed documents match. The memory holds mail from the day Gmail was "
            "connected, and amounts are known once the document reader has read a document."
            if q.structured
            else "No emails match."
        )
        notes = [*notes, empty]
    return QueryResult(
        topic=Topic.MAIL,
        title=title,
        columns=columns,
        rows=rows,
        count=found.count,
        notes=[*notes, *found.notes],
    )
