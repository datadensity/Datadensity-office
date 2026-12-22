"""Backend validation of what the AI read (plan §5.6).

`review()` is pure: given an extraction and the organisation's current books it
returns the issues a person should look at, plus the customer, vendor and
invoice the document appears to refer to. It runs again on every read of a
document, so matches stay current as contacts and records change.

Severities:
- error    the numbers or dates contradict each other; fix before using them
- warning  something to decide (new vendor, possible duplicate, ...)
- review   the AI itself was unsure; check the value against the document
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from enum import StrEnum
from uuid import UUID

from app.core.errors import DomainValidationError
from app.documents.extraction import DocumentType, Extraction
from app.finance.currency import is_currency
from app.finance.matching import ContactKeys, match_reasons, normalise_name
from app.finance.money import HUNDRED, ZERO, LineInput, calculate, quantize
from app.models.contacts import Contact, ContactStatus
from app.models.expenses import Expense, ExpenseStatus
from app.models.invoices import Invoice, InvoiceStatus

_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
SIMILAR_NAME = 0.85
# Inputs are stored with at most 4 decimals (services/finance/inputs.py).
_FOUR_PLACES = Decimal("0.0001")

# What each kind of document must show to become a record.
REQUIRED: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.PURCHASE_INVOICE: ("vendor_name", "issue_date", "total", "currency"),
    DocumentType.EXPENSE_RECEIPT: ("vendor_name", "issue_date", "total", "currency"),
    DocumentType.SALES_INVOICE: (
        "customer_name",
        "document_number",
        "issue_date",
        "total",
        "currency",
    ),
    DocumentType.CREDIT_NOTE: ("document_number", "total", "currency"),
    DocumentType.PAYMENT_CONFIRMATION: (),  # amount and date checked below: either field
    DocumentType.OTHER: (),
}
VENDOR_SIDE = frozenset({DocumentType.PURCHASE_INVOICE, DocumentType.EXPENSE_RECEIPT})


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    REVIEW = "review"


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    severity: Severity
    field: str | None = None


@dataclass(frozen=True)
class ContactMatch:
    id: UUID
    name: str
    reasons: list[str]  # tax_id / email / name, or "similar_name"

    @property
    def exact(self) -> bool:
        return "similar_name" not in self.reasons


@dataclass(frozen=True)
class RecordRef:
    entity: str  # invoice | expense | document
    id: UUID
    label: str
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Parsed:
    """The extraction's values as types, None where absent or unreadable."""

    currency: str | None
    subtotal: Decimal | None
    tax_total: Decimal | None
    total: Decimal | None
    amount_paid: Decimal | None
    issue_date: date | None
    due_date: date | None
    payment_date: date | None
    lines: list[LineInput]  # the lines a record would get (see proposed_lines)


@dataclass(frozen=True)
class Review:
    parsed: Parsed
    issues: list[Issue]
    vendor: ContactMatch | None = None
    customer: ContactMatch | None = None
    paid_invoice: RecordRef | None = None
    duplicates: list[RecordRef] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.severity == Severity.ERROR for i in self.issues)


@dataclass(frozen=True)
class Books:
    """The organisation's records a document is checked against."""

    organization_name: str
    vendors: Sequence[Contact]
    customers: Sequence[Contact]
    invoices: Sequence[Invoice]
    expenses: Sequence[Expense]
    # Other documents' extractions, for "already uploaded under another file".
    documents: Sequence[tuple[UUID, str, Extraction]] = ()  # (id, file_name, extraction)


# --- Parsing ------------------------------------------------------------------------


def parse_amount(text: str) -> Decimal | None:
    """'1234.50' -> Decimal; '' -> None. Raises ValueError for anything else
    ('1,234.50', '$12'): the schema asks for plain numbers, and guessing what a
    comma means is how amounts go wrong."""
    text = text.strip()
    if not text:
        return None
    if not _NUMBER.match(text):
        raise ValueError(text)
    try:
        return Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - the regex already guards
        raise ValueError(text) from exc


def parse_date(text: str) -> date | None:
    text = text.strip()
    return date.fromisoformat(text) if text else None


def _clean_rate(rate: Decimal) -> Decimal:
    return min(max(rate, ZERO), HUNDRED).quantize(_FOUR_PLACES)


def proposed_lines(
    x: Extraction, subtotal: Decimal | None, tax: Decimal | None, total: Decimal | None
) -> list[LineInput]:
    """Line items as a record would store them. Lines without a readable price
    are dropped; with no usable line, one line carries the document's totals."""
    lines: list[LineInput] = []
    for item in x.line_items:
        try:
            qty = parse_amount(item.quantity) or Decimal(1)
            price = parse_amount(item.unit_price)
            amount = parse_amount(item.amount)
            rate = parse_amount(item.tax_rate) or ZERO
        except ValueError:
            continue
        if qty <= 0:
            qty = Decimal(1)
        if price is None and amount is not None:
            price = amount / qty
        if price is None:
            continue
        lines.append(
            LineInput(
                (item.description or "Item")[:500],
                qty.quantize(_FOUR_PLACES),
                price.quantize(_FOUR_PLACES),
                _clean_rate(rate),
            )
        )
    if lines:
        return lines

    net = subtotal if subtotal is not None else (total - tax if total and tax else total)
    if net is None:
        return []
    rate = ZERO
    if tax and net:
        rate = _clean_rate(tax / net * HUNDRED)
    description = x.summary or x.document_number or "Document total"
    return [LineInput(description[:500], Decimal(1), net.quantize(_FOUR_PLACES), rate)]


# --- Review -------------------------------------------------------------------------


def review(x: Extraction, books: Books) -> Review:
    issues: list[Issue] = []

    def amount(name: str) -> Decimal | None:
        try:
            value = parse_amount(getattr(x, name))
        except ValueError:
            issues.append(_err("unreadable_amount", f"'{getattr(x, name)}' is not a number.", name))
            return None
        if value is not None and value < 0 and x.document_type != DocumentType.CREDIT_NOTE:
            issues.append(_warn("negative_amount", "The amount is negative.", name))
        return value

    def day(name: str) -> date | None:
        try:
            return parse_date(getattr(x, name))
        except ValueError:
            issues.append(_err("unreadable_date", f"'{getattr(x, name)}' is not a date.", name))
            return None

    currency = x.currency.strip().upper() or None
    if currency and not is_currency(currency):
        issues.append(_err("unknown_currency", f"'{currency}' is not a currency code.", "currency"))
        currency = None
    subtotal, tax, total, paid = (
        amount(n) for n in ("subtotal", "tax_total", "total", "amount_paid")
    )
    issued, due, paid_on = (day(n) for n in ("issue_date", "due_date", "payment_date"))
    lines = proposed_lines(x, subtotal, tax, total)
    parsed = Parsed(currency, subtotal, tax, total, paid, issued, due, paid_on, lines)

    for name in REQUIRED[x.document_type]:
        if not getattr(x, name).strip():
            issues.append(_err("missing", f"{_label(name)} is missing.", name))
    if x.document_type == DocumentType.PAYMENT_CONFIRMATION:
        if paid is None and total is None:
            issues.append(_err("missing", "The amount paid is missing.", "amount_paid"))
        if paid_on is None and issued is None:
            issues.append(_err("missing", "The payment date is missing.", "payment_date"))
    if x.document_type == DocumentType.OTHER:
        issues.append(
            _warn("not_financial", "This doesn't look like an invoice, bill or receipt.", None)
        )

    if issued and due and due < issued:
        issues.append(
            _err("due_before_issue", "The due date is before the issue date.", "due_date")
        )
    issues += _arithmetic(parsed)

    for name in dict.fromkeys(x.uncertain_fields):
        issues.append(
            Issue(
                "uncertain",
                f"Check {_label(name).lower()}: the AI was unsure.",
                Severity.REVIEW,
                name,
            )
        )
    # Both append to `issues` (the same list object the Review carries).
    return _references(x, books, _identify(x, books, Review(parsed=parsed, issues=issues)))


def _arithmetic(p: Parsed) -> list[Issue]:
    if p.currency is None or p.total is None:
        return []
    issues = []
    q = lambda v: quantize(v, p.currency)  # noqa: E731
    if (
        p.subtotal is not None
        and p.tax_total is not None
        and q(p.subtotal + p.tax_total) != q(p.total)
    ):
        issues.append(
            _err(
                "totals_mismatch",
                f"Subtotal {p.subtotal} + tax {p.tax_total} is not the total {p.total}.",
                "total",
            )
        )
    if p.lines:
        try:
            _, computed = calculate(p.lines, p.currency)
        except DomainValidationError as exc:
            return [*issues, _warn("lines_invalid", exc.message, "line_items")]
        if computed.total != q(p.total):
            issues.append(
                _warn(
                    "lines_mismatch",
                    f"The lines add up to {computed.total} (with tax), not {q(p.total)}. "
                    "Check quantities, prices, tax rates and discounts.",
                    "line_items",
                )
            )
    return issues


def _identify(x: Extraction, books: Books, r: Review) -> Review:
    issues = r.issues
    vendor = customer = None
    if x.document_type in VENDOR_SIDE and x.vendor_name:
        vendor = match_contact(
            ContactKeys(x.vendor_name, x.vendor_email, x.vendor_tax_id), books.vendors
        )
        _add(issues, _contact_issue("vendor", x.vendor_name, vendor))
        if _similar(x.vendor_name, books.organization_name):
            issues.append(
                _warn(
                    "issued_by_you",
                    "This looks issued by your own organisation. Is it a sales invoice?",
                    "document_type",
                )
            )
    if x.document_type == DocumentType.SALES_INVOICE and x.customer_name:
        customer = match_contact(
            ContactKeys(x.customer_name, x.customer_email, x.customer_tax_id), books.customers
        )
        _add(issues, _contact_issue("customer", x.customer_name, customer))
    return Review(r.parsed, issues, vendor, customer)


def _references(x: Extraction, books: Books, r: Review) -> Review:
    """Existing records this document repeats or settles (plan §5.6)."""
    duplicates: list[RecordRef] = []
    paid_invoice = None
    number = x.document_number.strip().casefold()
    p = r.parsed

    if x.document_type == DocumentType.SALES_INVOICE and number:
        duplicates += [
            RecordRef("invoice", i.id, i.invoice_number, ["same_number"])
            for i in books.invoices
            if i.status != InvoiceStatus.CANCELLED and i.invoice_number.casefold() == number
        ]

    if x.document_type in VENDOR_SIDE:
        vendor_id = r.vendor.id if r.vendor and r.vendor.exact else None
        for e in books.expenses:
            if e.status == ExpenseStatus.CANCELLED:
                continue
            reasons = []
            if (
                vendor_id
                and e.vendor_id == vendor_id
                and number
                and ((e.reference or "").strip().casefold() == number)
            ):
                reasons.append("same_reference")
            if (
                p.issue_date == e.expense_date
                and p.total is not None
                and p.currency == e.currency
                and e.total == quantize(p.total, e.currency)
                and (vendor_id is None or e.vendor_id == vendor_id)
            ):
                reasons.append("same_date_and_amount")
            if reasons:
                label = e.reference or f"{e.expense_date} {e.total} {e.currency}"
                duplicates.append(RecordRef("expense", e.id, label, reasons))

    if x.document_type == DocumentType.PAYMENT_CONFIRMATION:
        target = (x.paid_document_number or x.document_number).strip().casefold()
        matches = [i for i in books.invoices if target and i.invoice_number.casefold() == target]
        if matches:
            inv = matches[0]
            paid_invoice = RecordRef("invoice", inv.id, inv.invoice_number, ["same_number"])
            amount = p.amount_paid if p.amount_paid is not None else p.total
            if amount is not None and amount > inv.balance:
                r.issues.append(
                    _warn(
                        "overpayment",
                        f"The payment {amount} is more than the invoice balance {inv.balance}.",
                        "amount_paid",
                    )
                )
        else:
            r.issues.append(
                _warn(
                    "invoice_not_found",
                    "No invoice with this number was found to apply the payment to.",
                    "paid_document_number",
                )
            )

    if number:
        vendor_key = normalise_name(x.vendor_name)
        for doc_id, file_name, other in books.documents:
            if (
                other.document_type == x.document_type
                and other.document_number.strip().casefold() == number
                and normalise_name(other.vendor_name) == vendor_key
            ):
                duplicates.append(RecordRef("document", doc_id, file_name, ["same_number"]))

    if duplicates:
        r.issues.append(
            _warn(
                "possible_duplicate",
                "This may already be recorded. Check the matches before creating a record.",
                "document_number",
            )
        )
    return Review(r.parsed, r.issues, r.vendor, r.customer, paid_invoice, duplicates)


# --- Matching -----------------------------------------------------------------------


def _similar(a: str, b: str) -> bool:
    na, nb = normalise_name(a), normalise_name(b)
    return bool(na and nb) and SequenceMatcher(None, na, nb).ratio() >= SIMILAR_NAME


def match_contact(probe: ContactKeys, contacts: Sequence[Contact]) -> ContactMatch | None:
    """The active contact this name/email/tax id refers to: an exact match
    (see finance/matching.py) wins; otherwise the closest similar name."""
    active = [c for c in contacts if c.status == ContactStatus.ACTIVE]
    for c in active:
        reasons = match_reasons(probe, ContactKeys(c.name, c.email, c.tax_id))
        if reasons:
            return ContactMatch(c.id, c.name, [str(r) for r in reasons])
    target = normalise_name(probe.name)
    best: tuple[float, Contact] | None = None
    for c in active:
        ratio = SequenceMatcher(None, target, normalise_name(c.name)).ratio()
        if ratio >= SIMILAR_NAME and (best is None or ratio > best[0]):
            best = (ratio, c)
    return ContactMatch(best[1].id, best[1].name, ["similar_name"]) if best else None


def _contact_issue(kind: str, name: str, match: ContactMatch | None) -> Issue | None:
    if match is None:
        return _warn(
            f"new_{kind}", f"No {kind} named '{name}' yet. Create one or pick one.", f"{kind}_name"
        )
    if not match.exact:
        return Issue(
            f"similar_{kind}",
            f"'{name}' looks like the existing {kind} '{match.name}'. Confirm it is the same.",
            Severity.REVIEW,
            f"{kind}_name",
        )
    return None


# --- Helpers ------------------------------------------------------------------------


def _add(issues: list[Issue], issue: Issue | None) -> None:
    if issue is not None:
        issues.append(issue)


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()


def _err(code: str, message: str, field_name: str | None) -> Issue:
    return Issue(code, message, Severity.ERROR, field_name)


def _warn(code: str, message: str, field_name: str | None) -> Issue:
    return Issue(code, message, Severity.WARNING, field_name)
