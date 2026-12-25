"""What a reviewer saw, and how to tell whether the record still says that.

`snapshot` turns a record and its lines into the request's payload (shown on
the approval page and kept for the audit trail) and a fingerprint of the
content that matters: who, when, what, how much. Status, version, payments and
timestamps are left out on purpose; they change legitimately after approval.

Versions catch every change made through Datadensity office; the fingerprint also
catches edits made directly in the spreadsheet, which don't bump the version.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.models.approvals import ApprovalEntity
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.lines import LineItem

# Google Sheets holds at most 50,000 characters in a cell. The fingerprint always
# covers every line; the stored payload drops the lines beyond this size.
MAX_PAYLOAD_CHARS = 40_000


@dataclass(frozen=True)
class Snapshot:
    entity: ApprovalEntity
    summary: str
    payload: dict[str, Any]
    fingerprint: str


def _num(value: Decimal) -> str:
    """Same text for equal amounts, however they were stored ("1500" / "1500.00")."""
    text = f"{value.normalize():f}"
    return "0" if text in ("-0", "") else text


def _lines(lines: Sequence[LineItem]) -> list[dict[str, Any]]:
    return [
        {
            "description": line.description,
            "quantity": _num(line.quantity),
            "unit_price": _num(line.unit_price),
            "tax_rate": _num(line.tax_rate),
            "line_total": _num(line.line_total),
        }
        for line in sorted(lines, key=lambda item: item.position)
    ]


def _fingerprint(content: dict[str, Any]) -> str:
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _payload(content: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    payload = content | extra
    if len(json.dumps(payload, default=str)) > MAX_PAYLOAD_CHARS:
        payload = payload | {"lines": [], "lines_omitted": len(content["lines"])}
    return payload


def invoice_snapshot(
    invoice: Invoice, lines: Sequence[LineItem], customer_name: str | None
) -> Snapshot:
    content = {
        "invoice_number": invoice.invoice_number,
        "customer_id": str(invoice.customer_id),
        "issue_date": invoice.issue_date.isoformat(),
        "due_date": invoice.due_date.isoformat(),
        "currency": invoice.currency,
        "subtotal": _num(invoice.subtotal),
        "tax_total": _num(invoice.tax_total),
        "total": _num(invoice.total),
        "notes": invoice.notes or "",
        "document_id": str(invoice.document_id) if invoice.document_id else "",
        "lines": _lines(lines),
    }
    party = customer_name or "unknown customer"
    return Snapshot(
        entity=ApprovalEntity.INVOICE,
        summary=f"Invoice {invoice.invoice_number} · {party}",
        payload=_payload(content, {"counterparty": party}),
        fingerprint=_fingerprint(content),
    )


def expense_snapshot(
    expense: Expense, lines: Sequence[LineItem], vendor_name: str | None
) -> Snapshot:
    content = {
        "vendor_id": str(expense.vendor_id) if expense.vendor_id else "",
        "expense_date": expense.expense_date.isoformat(),
        "category": expense.category,
        "description": expense.description or "",
        "reference": expense.reference or "",
        "currency": expense.currency,
        "subtotal": _num(expense.subtotal),
        "tax_total": _num(expense.tax_total),
        "total": _num(expense.total),
        "document_id": str(expense.document_id) if expense.document_id else "",
        "lines": _lines(lines),
    }
    party = vendor_name or "no vendor"
    what = expense.reference or expense.category
    return Snapshot(
        entity=ApprovalEntity.EXPENSE,
        summary=f"Expense {what} · {party}",
        payload=_payload(content, {"counterparty": party}),
        fingerprint=_fingerprint(content),
    )
