"""Invoice headers (plan §4.3). Lines live in `models/lines.py`."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.models.base import BaseRecord


class InvoiceStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    SENT = "SENT"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    # Never stored: shown instead of SENT / PARTIALLY_PAID once the due date has
    # passed (finance/lifecycle.py), so it can't go stale in the spreadsheet.
    OVERDUE = "OVERDUE"
    CANCELLED = "CANCELLED"


class Invoice(BaseRecord):
    status: InvoiceStatus = InvoiceStatus.DRAFT
    invoice_number: str
    customer_id: UUID
    issue_date: date
    due_date: date
    currency: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    amount_paid: Decimal = Decimal(0)
    notes: str | None = None
    document_id: UUID | None = None
    line_set_id: UUID
    # The customer's name when the invoice was last saved, for people reading
    # the sheet (customer_id is the reference the app uses).
    customer_name: str | None = None

    @property
    def balance(self) -> Decimal:
        return self.total - self.amount_paid
