"""Line items of invoices and expenses (InvoiceItems / ExpenseItems tabs).

A document's lines are written as a *line set*: every line carries the
`line_set_id` of the set it belongs to, and the document header points at its
current set. Editing lines writes a new set and then switches the header to it,
so a reader never sees half-old, half-new lines (decisions.md D-018).
"""

from decimal import Decimal
from uuid import UUID

from app.models.base import BaseRecord


class LineItem(BaseRecord):
    line_set_id: UUID
    position: int
    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal  # percent
    line_subtotal: Decimal
    line_tax: Decimal
    line_total: Decimal


class InvoiceItem(LineItem):
    invoice_id: UUID


class ExpenseItem(LineItem):
    expense_id: UUID
