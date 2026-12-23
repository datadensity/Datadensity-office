"""Expenses (plan §4.4). Lines live in `models/lines.py`."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.models.base import BaseRecord


class ExpenseStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    CANCELLED = "CANCELLED"


class PaymentStatus(StrEnum):
    UNPAID = "UNPAID"
    PAID = "PAID"


class Expense(BaseRecord):
    status: ExpenseStatus = ExpenseStatus.DRAFT
    vendor_id: UUID | None = None
    expense_date: date
    category: str
    description: str | None = None
    reference: str | None = None  # the vendor's bill or receipt number
    currency: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    payment_status: PaymentStatus = PaymentStatus.UNPAID
    document_id: UUID | None = None  # receipt (Documents tab, Phase 5)
    line_set_id: UUID
    # The vendor's name when the expense was last saved, for people reading the
    # sheet (vendor_id is the reference the app uses).
    vendor_name: str | None = None
