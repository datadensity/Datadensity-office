"""Response shapes for the finance API. Request bodies are the service inputs
(`services/finance/*Input`), plus a `version` on updates. Decimal amounts are
serialised as strings ("1234.50"), so no precision is lost in JSON."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.api.schemas.banking import TransactionOut
from app.finance.matching import MatchReason
from app.models.contacts import Contact, ContactStatus, Customer, Vendor
from app.models.expenses import ExpenseStatus, PaymentStatus
from app.models.invoices import InvoiceStatus
from app.models.lines import LineItem
from app.services.finance.contacts import ContactMatch, CustomerInput, VendorInput
from app.services.finance.expenses import ExpenseInput, ExpenseView, VendorTotals
from app.services.finance.invoices import CurrencyTotals, InvoiceInput, InvoiceView
from app.services.finance.overview import AccountBalance, ActivityItem, Attention, Overview
from app.services.finance.summary import FinanceSummary

# --- Contacts ---------------------------------------------------------------------------


class CustomerUpdate(CustomerInput):
    version: int


class VendorUpdate(VendorInput):
    version: int


class InvoiceUpdate(InvoiceInput):
    version: int


class ExpenseUpdate(ExpenseInput):
    version: int


class ContactRef(BaseModel):
    id: UUID
    name: str
    status: ContactStatus

    @classmethod
    def of(cls, c: Contact | None) -> "ContactRef | None":
        return cls(id=c.id, name=c.name, status=c.status) if c else None


class CustomerMatchOut(BaseModel):
    customer: Customer
    reasons: list[MatchReason]

    @classmethod
    def of(cls, m: ContactMatch[Customer]) -> "CustomerMatchOut":
        return cls(customer=m.contact, reasons=m.reasons)


class VendorMatchOut(BaseModel):
    vendor: Vendor
    reasons: list[MatchReason]

    @classmethod
    def of(cls, m: ContactMatch[Vendor]) -> "VendorMatchOut":
        return cls(vendor=m.contact, reasons=m.reasons)


# --- Lines ------------------------------------------------------------------------------


class LineOut(BaseModel):
    id: UUID
    position: int
    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    line_subtotal: Decimal
    line_tax: Decimal
    line_total: Decimal

    @classmethod
    def of(cls, line: LineItem) -> "LineOut":
        return cls.model_validate(line, from_attributes=True)


# --- Invoices ---------------------------------------------------------------------------


class InvoiceOut(BaseModel):
    id: UUID
    version: int
    invoice_number: str
    status: InvoiceStatus  # as displayed (OVERDUE derived from the due date)
    stored_status: InvoiceStatus
    customer_id: UUID
    customer: ContactRef | None
    issue_date: date
    due_date: date
    currency: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    amount_paid: Decimal
    balance_due: Decimal
    notes: str | None
    document_id: UUID | None
    source: str | None
    created_at: datetime
    updated_at: datetime
    lines: list[LineOut] | None  # only on single-invoice responses
    # Payments received into bank or cash accounts, oldest first, void ones
    # included (D-047). Only on single-invoice responses.
    receipts: list[TransactionOut] | None = None

    @classmethod
    def of(cls, v: InvoiceView) -> "InvoiceOut":
        i = v.invoice
        return cls(
            id=i.id,
            version=i.version,
            invoice_number=i.invoice_number,
            status=v.status,
            stored_status=i.status,
            customer_id=i.customer_id,
            customer=ContactRef.of(v.customer),
            issue_date=i.issue_date,
            due_date=i.due_date,
            currency=i.currency,
            subtotal=i.subtotal,
            tax_total=i.tax_total,
            total=i.total,
            amount_paid=i.amount_paid,
            balance_due=i.balance,
            notes=i.notes,
            document_id=i.document_id,
            source=i.source,
            created_at=i.created_at,
            updated_at=i.updated_at,
            lines=None if v.lines is None else [LineOut.of(line) for line in v.lines],
            receipts=None if v.receipts is None else [TransactionOut.of(t) for t in v.receipts],
        )


class CurrencyTotalsOut(BaseModel):
    currency: str
    invoiced: Decimal
    paid: Decimal
    outstanding: Decimal

    @classmethod
    def of(cls, t: CurrencyTotals) -> "CurrencyTotalsOut":
        return cls.model_validate(t, from_attributes=True)


class CustomerHistoryOut(BaseModel):
    customer: Customer
    invoices: list[InvoiceOut]
    totals: list[CurrencyTotalsOut]


# --- Expenses ---------------------------------------------------------------------------


class ExpenseOut(BaseModel):
    id: UUID
    version: int
    status: ExpenseStatus
    vendor_id: UUID | None
    vendor: ContactRef | None
    expense_date: date
    category: str
    description: str | None
    reference: str | None
    currency: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    payment_status: PaymentStatus
    document_id: UUID | None
    source: str | None
    created_at: datetime
    updated_at: datetime
    lines: list[LineOut] | None
    # The posted payment from a bank or cash account, when paid (D-047).
    payment: TransactionOut | None = None

    @classmethod
    def of(cls, v: ExpenseView) -> "ExpenseOut":
        e = v.expense
        return cls(
            id=e.id,
            version=e.version,
            status=e.status,
            vendor_id=e.vendor_id,
            vendor=ContactRef.of(v.vendor),
            expense_date=e.expense_date,
            category=e.category,
            description=e.description,
            reference=e.reference,
            currency=e.currency,
            subtotal=e.subtotal,
            tax_total=e.tax_total,
            total=e.total,
            payment_status=e.payment_status,
            document_id=e.document_id,
            source=e.source,
            created_at=e.created_at,
            updated_at=e.updated_at,
            lines=None if v.lines is None else [LineOut.of(line) for line in v.lines],
            payment=TransactionOut.of(v.payment) if v.payment else None,
        )


class VendorTotalsOut(BaseModel):
    currency: str
    total: Decimal
    unpaid: Decimal

    @classmethod
    def of(cls, t: VendorTotals) -> "VendorTotalsOut":
        return cls.model_validate(t, from_attributes=True)


class VendorHistoryOut(BaseModel):
    vendor: Vendor
    expenses: list[ExpenseOut]
    totals: list[VendorTotalsOut]


# --- Reference data ---------------------------------------------------------------------


class CurrencyOut(BaseModel):
    code: str
    minor_units: int


class ReferenceOut(BaseModel):
    currencies: list[CurrencyOut]
    expense_categories: list[str]
    default_payment_terms_days: int


# --- Overview ---------------------------------------------------------------------------


class AttentionOut(BaseModel):
    approvals: int
    messages: int
    documents: int
    inbox: int  # messages + documents
    reimbursements: int = 0  # claims waiting for a decision; owners and admins only

    @classmethod
    def of(cls, a: Attention) -> "AttentionOut":
        return cls(
            approvals=a.approvals,
            messages=a.messages,
            documents=a.documents,
            inbox=a.inbox,
            reimbursements=a.reimbursements,
        )


class OverviewOut(BaseModel):
    summary: FinanceSummary
    attention: AttentionOut
    activity: list[ActivityItem]
    accounts: list[AccountBalance] | None = None  # bank and cash balances (D-047)

    @classmethod
    def of(cls, o: Overview) -> "OverviewOut":
        return cls(
            summary=o.summary,
            attention=AttentionOut.of(o.attention),
            activity=o.activity,
            accounts=o.accounts,
        )
