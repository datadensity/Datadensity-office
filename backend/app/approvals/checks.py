"""What a reviewer should know before approving (plan §7.2).

Pure functions over records the service has already read:
- `checks`: validation results (warnings and notes, never blocking: the
  reviewer decides; a changed record is handled by the workflow, not here);
- `missing`: information the record lacks;
- `source_review`: when the record came from a document, how far to trust it:
  the fields the AI was unsure about, and where the record now differs from
  what the document says.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from app.documents.review import parse_amount, parse_date
from app.models.contacts import Contact, ContactStatus, Customer
from app.models.documents import Document
from app.models.expenses import Expense, ExpenseStatus
from app.models.invoices import Invoice, InvoiceStatus

DUPLICATE_WINDOW_DAYS = 7


class Level(StrEnum):
    WARNING = "warning"
    NOTE = "note"


class Confidence(StrEnum):
    HIGH = "high"  # read from a document, nothing flagged, matches it
    MEDIUM = "medium"  # the AI was unsure about some fields
    LOW = "low"  # the record differs from its document


@dataclass(frozen=True)
class Check:
    level: Level
    code: str
    message: str


@dataclass(frozen=True)
class SourceReview:
    document_id: str
    file_name: str
    summary: str
    uncertain_fields: list[str] = field(default_factory=list)
    differences: list[str] = field(default_factory=list)

    @property
    def confidence(self) -> Confidence:
        if self.differences:
            return Confidence.LOW
        return Confidence.MEDIUM if self.uncertain_fields else Confidence.HIGH


def _warn(code: str, message: str) -> Check:
    return Check(Level.WARNING, code, message)


def _note(code: str, message: str) -> Check:
    return Check(Level.NOTE, code, message)


def _party(kind: str, contact: Contact | None) -> list[Check]:
    if contact is None:
        return [_warn(f"{kind}_missing", f"The {kind} record can't be found.")]
    if contact.status == ContactStatus.ARCHIVED:
        return [_warn(f"{kind}_archived", f"{contact.name} is archived.")]
    return []


def invoice_checks(
    invoice: Invoice, customer: Customer | None, others: Sequence[Invoice], today: date
) -> list[Check]:
    found = _party("customer", customer)
    if invoice.total <= 0:
        found.append(_warn("zero_total", "The total is zero."))
    if invoice.due_date < today:
        found.append(
            _warn("due_passed", f"The due date ({invoice.due_date.isoformat()}) has passed.")
        )
    if customer and customer.currency and customer.currency != invoice.currency:
        found.append(
            _note(
                "other_currency",
                f"Billed in {invoice.currency}; {customer.name} is usually billed in "
                f"{customer.currency}.",
            )
        )
    for other in others:
        if (
            other.id != invoice.id
            and other.status not in (InvoiceStatus.CANCELLED, InvoiceStatus.DRAFT)
            and other.customer_id == invoice.customer_id
            and other.currency == invoice.currency
            and other.total == invoice.total
            and abs((other.issue_date - invoice.issue_date).days) <= DUPLICATE_WINDOW_DAYS
        ):
            found.append(
                _warn(
                    "possible_duplicate",
                    f"{other.invoice_number} bills the same customer the same amount "
                    f"({other.issue_date.isoformat()}).",
                )
            )
    return found


def invoice_missing(customer: Customer | None) -> list[str]:
    if customer is None:
        return []
    missing = []
    if not customer.email:
        missing.append("Customer email, needed to send the invoice.")
    if not customer.billing_address:
        missing.append("Customer billing address.")
    return missing


def expense_checks(
    expense: Expense, vendor: Contact | None, others: Sequence[Expense], today: date
) -> list[Check]:
    found = _party("vendor", vendor) if expense.vendor_id else []
    if expense.total <= 0:
        found.append(_warn("zero_total", "The total is zero."))
    if expense.expense_date > today:
        found.append(
            _warn("future_date", f"The expense date ({expense.expense_date.isoformat()}) is ahead.")
        )
    if vendor and vendor.currency and vendor.currency != expense.currency:
        found.append(
            _note(
                "other_currency",
                f"Recorded in {expense.currency}; {vendor.name} usually bills in "
                f"{vendor.currency}.",
            )
        )
    for other in others:
        if other.id == expense.id or other.status == ExpenseStatus.CANCELLED:
            continue
        if other.vendor_id != expense.vendor_id:
            continue
        same_ref = bool(
            expense.vendor_id
            and expense.reference
            and other.reference
            and other.reference.strip().casefold() == expense.reference.strip().casefold()
        )
        same_amount = (
            other.expense_date == expense.expense_date
            and other.total == expense.total
            and other.currency == expense.currency
        )
        if same_ref or same_amount:
            why = "the same bill number" if same_ref else "the same date and amount"
            found.append(
                _warn(
                    "possible_duplicate",
                    f"Another expense has {why} ({other.expense_date.isoformat()}, "
                    f"{other.total} {other.currency}).",
                )
            )
    return found


def expense_missing(expense: Expense) -> list[str]:
    missing = []
    if not expense.vendor_id:
        missing.append("Vendor.")
    if not expense.document_id:
        missing.append("Receipt or bill (no document attached).")
    if expense.vendor_id and not expense.reference:
        missing.append("The vendor's bill number.")
    return missing


def _differs_amount(label: str, read: str, actual: Decimal, out: list[str]) -> None:
    value = parse_amount(read) if read else None
    if value is not None and value != actual:
        out.append(f"{label}: the document says {read}, the record has {actual}.")


def _differs_date(label: str, read: str, actual: date, out: list[str]) -> None:
    value = parse_date(read) if read else None
    if value is not None and value != actual:
        out.append(f"{label}: the document says {read}, the record has {actual.isoformat()}.")


def source_review(record: Invoice | Expense, document: Document | None) -> SourceReview | None:
    """None when the record wasn't made from a document (or it wasn't read)."""
    if document is None:
        return None
    x = document.extraction
    review = SourceReview(
        document_id=str(document.id),
        file_name=document.file_name,
        summary=x.summary if x else "",
        uncertain_fields=list(x.uncertain_fields) if x else [],
    )
    if x is None:
        return review
    diffs = review.differences
    _differs_amount("Total", x.total, record.total, diffs)
    if x.currency and x.currency.strip().upper() != record.currency:
        diffs.append(f"Currency: the document says {x.currency}, the record has {record.currency}.")
    if isinstance(record, Invoice):
        _differs_date("Issue date", x.issue_date, record.issue_date, diffs)
        if x.document_number and x.document_number.strip() != record.invoice_number:
            diffs.append(
                f"Number: the document says {x.document_number}, "
                f"the record has {record.invoice_number}."
            )
    else:
        _differs_date("Date", x.issue_date, record.expense_date, diffs)
        if (
            x.document_number
            and record.reference
            and x.document_number.strip().casefold() != record.reference.strip().casefold()
        ):
            diffs.append(
                f"Bill number: the document says {x.document_number}, "
                f"the record has {record.reference}."
            )
    return review
