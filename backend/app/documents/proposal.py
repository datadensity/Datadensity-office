"""The financial record a reviewed document suggests (plan §5.3, last step).

A proposal is a pre-filled draft, never a record: a person opens it in the
normal expense or invoice form, checks it, and saves it. Values use the same
field names as the finance API's request bodies, so the form can submit them
as they are (plus whatever the person changes).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.documents.extraction import DocumentType, Extraction
from app.documents.review import VENDOR_SIDE, Review
from app.finance.categories import EXPENSE_CATEGORIES


class ProposalKind(StrEnum):
    EXPENSE = "expense"
    INVOICE = "invoice"
    PAYMENT = "payment"  # record a payment against an existing invoice


@dataclass(frozen=True)
class Proposal:
    kind: ProposalKind
    values: dict[str, Any]


def _lines(r: Review) -> list[dict[str, str]]:
    return [
        {
            "description": line.description,
            "quantity": str(line.quantity.normalize()),
            "unit_price": str(line.unit_price),
            "tax_rate": str(line.tax_rate.normalize()),
        }
        for line in r.parsed.lines
    ]


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def propose(x: Extraction, r: Review) -> Proposal | None:
    p = r.parsed
    if x.document_type in VENDOR_SIDE:
        fully_paid = p.amount_paid is not None and p.total is not None and p.amount_paid >= p.total
        paid = x.document_type == DocumentType.EXPENSE_RECEIPT or fully_paid
        category = x.expense_category if x.expense_category in EXPENSE_CATEGORIES else "Other"
        return Proposal(
            ProposalKind.EXPENSE,
            {
                # Only an exact match is filled in; a similar name is left for
                # the person to confirm (review flags it).
                "vendor_id": str(r.vendor.id) if r.vendor and r.vendor.exact else None,
                "vendor_name": x.vendor_name or None,
                "expense_date": _iso(p.issue_date),
                "category": category,
                "description": x.summary or None,
                "reference": x.document_number[:50] or None,
                "currency": p.currency,
                "payment_status": "PAID" if paid else "UNPAID",
                "lines": _lines(r),
            },
        )
    if x.document_type == DocumentType.SALES_INVOICE:
        return Proposal(
            ProposalKind.INVOICE,
            {
                "customer_id": str(r.customer.id) if r.customer and r.customer.exact else None,
                "customer_name": x.customer_name or None,
                "invoice_number": x.document_number[:50] or None,
                "issue_date": _iso(p.issue_date),
                "due_date": _iso(p.due_date),
                "currency": p.currency,
                "notes": x.summary or None,
                "lines": _lines(r),
            },
        )
    if x.document_type == DocumentType.PAYMENT_CONFIRMATION and r.paid_invoice:
        amount = p.amount_paid if p.amount_paid is not None else p.total
        return Proposal(
            ProposalKind.PAYMENT,
            {
                "invoice_id": str(r.paid_invoice.id),
                "amount": str(amount) if amount is not None else None,
                "payment_date": _iso(p.payment_date or p.issue_date),
                "payment_reference": x.payment_reference or None,
            },
        )
    return None
