"""Reimbursement claims (D-049): money an employee spent for work, claimed in
the employee portal and decided by an owner or admin.

SUBMITTED -> APPROVED -> PAID, or SUBMITTED -> REJECTED, or SUBMITTED ->
WITHDRAWN (by the employee). An approved claim becomes an approved expense
(`expense_id`), so it is in the books; paying it pays that expense from a bank
or cash account (D-047).
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.models.base import BaseRecord


class ReimbursementStatus(StrEnum):
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PAID = "PAID"
    WITHDRAWN = "WITHDRAWN"


# What employees choose from, and the expense category each one is booked under.
REIMBURSEMENT_CATEGORIES: dict[str, str] = {
    "Travel": "Travel",
    "Local conveyance": "Travel",
    "Fuel": "Travel",
    "Accommodation": "Travel",
    "Meals": "Meals and entertainment",
    "Client meeting": "Meals and entertainment",
    "Telephone and internet": "Telephone and internet",
    "Office supplies": "Office supplies",
    "Training": "Training and education",
    "Other": "Other",
}


class Reimbursement(BaseRecord):
    status: ReimbursementStatus = ReimbursementStatus.SUBMITTED
    claim_number: str  # "RMB-0001": per organisation, never reused
    employee_id: UUID
    employee_code: str
    employee_name: str
    expense_date: date  # when the money was spent
    category: str  # a key of REIMBURSEMENT_CATEGORIES
    description: str  # what it was for
    amount: Decimal
    currency: str
    receipt_file_id: str | None = None  # Drive, in the employee's HR folder
    no_receipt_reason: str | None = None  # required when there is no receipt
    submitted_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None  # the owner's or admin's email
    decision_note: str | None = None  # required when rejecting
    expense_id: UUID | None = None  # the approved expense in the books
    paid_at: datetime | None = None
    payment_reference: str | None = None  # UTR, cheque number
