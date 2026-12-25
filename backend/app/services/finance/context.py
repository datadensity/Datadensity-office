"""Everything the finance services need for one organisation and one request."""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from app.models.accounting import SyncRecord
from app.models.approvals import ApprovalRequest
from app.models.banking import BankAccount, BankTransaction
from app.models.contacts import Customer, Vendor
from app.models.documents import Document
from app.models.employees import Employee
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.lines import ExpenseItem, InvoiceItem
from app.models.messages import Message
from app.models.payroll import PayrollRun, Payslip
from app.models.reimbursements import Reimbursement
from app.storage.base import Repository
from app.storage.locks import WriteLock


@dataclass(frozen=True)
class FinanceContext:
    organization_id: UUID
    base_currency: str
    timezone: str
    is_manager: bool
    # Held across multi-step writes (lines + header, number allocation + create).
    lock: WriteLock
    customers: Repository[Customer]
    vendors: Repository[Vendor]
    invoices: Repository[Invoice]
    invoice_items: Repository[InvoiceItem]
    expenses: Repository[Expense]
    expense_items: Repository[ExpenseItem]
    documents: Repository[Document]
    approvals: Repository[ApprovalRequest]
    messages: Repository[Message]
    accounting: Repository[SyncRecord]  # AccountingSync tab (Phase 10)
    bank_accounts: Repository[BankAccount]  # D-047
    bank_transactions: Repository[BankTransaction]
    employees: Repository[Employee]  # D-048
    reimbursements: Repository[Reimbursement]  # D-049
    payroll_runs: Repository[PayrollRun]  # D-051
    payslips: Repository[Payslip]
    # Who is acting, as written to the audit log ("user:<email>", "system:<name>").
    actor: str = "system"

    def today(self) -> date:
        """'Today' in the organisation's time zone (due dates, overdue, this month)."""
        return datetime.now(ZoneInfo(self.timezone)).date()
