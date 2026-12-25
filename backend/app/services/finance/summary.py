"""Figures for the overview screen. Amounts are kept per currency: Datadensity office
never converts between currencies (no exchange rates yet), so it never adds
rupees to dollars."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.finance.lifecycle import PAYABLE, is_overdue
from app.finance.money import ZERO
from app.models.contacts import Customer, Vendor
from app.models.expenses import Expense, ExpenseStatus, PaymentStatus
from app.models.invoices import Invoice, InvoiceStatus
from app.services.finance.context import FinanceContext

# Invoices that count as revenue: approved for sending, whether paid or not.
INVOICED = PAYABLE | {InvoiceStatus.PAID}


@dataclass
class CurrencyFigures:
    currency: str
    invoiced: Decimal = ZERO  # every invoice past approval (approved, sent, paid)
    collected: Decimal = ZERO  # payments recorded against those invoices
    receivable: Decimal = ZERO  # approved/sent invoices, not yet paid
    overdue: Decimal = ZERO
    expenses_this_month: Decimal = ZERO
    unpaid_expenses: Decimal = ZERO


@dataclass
class FinanceSummary:
    currencies: list[CurrencyFigures] = field(default_factory=list)
    invoices: int = 0
    expenses: int = 0
    overdue_invoices: int = 0
    draft_invoices: int = 0
    invoices_awaiting_approval: int = 0
    expenses_awaiting_approval: int = 0
    customers: int = 0
    vendors: int = 0


async def summarise(ctx: FinanceContext) -> FinanceSummary:
    org = ctx.organization_id
    return summarise_records(
        invoices=await ctx.invoices.list(org),
        expenses=await ctx.expenses.list(org),
        customers=await ctx.customers.list(org),
        vendors=await ctx.vendors.list(org),
        today=ctx.today(),
        base=ctx.base_currency,
    )


def summarise_records(
    *,
    invoices: list[Invoice],
    expenses: list[Expense],
    customers: list[Customer],
    vendors: list[Vendor],
    today: date,
    base: str,
) -> FinanceSummary:
    figures: dict[str, CurrencyFigures] = defaultdict(lambda: CurrencyFigures(""))
    summary = FinanceSummary(
        invoices=len(invoices),
        expenses=len(expenses),
        customers=len(customers),
        vendors=len(vendors),
    )

    def bucket(currency: str) -> CurrencyFigures:
        f = figures[currency]
        f.currency = currency
        return f

    for i in invoices:
        if i.status == InvoiceStatus.DRAFT:
            summary.draft_invoices += 1
        elif i.status == InvoiceStatus.PENDING_APPROVAL:
            summary.invoices_awaiting_approval += 1
        if i.status in INVOICED:
            bucket(i.currency).invoiced += i.total
            bucket(i.currency).collected += i.amount_paid
        if i.status in PAYABLE:
            bucket(i.currency).receivable += i.balance
        if is_overdue(i, today):
            summary.overdue_invoices += 1
            bucket(i.currency).overdue += i.balance

    for e in expenses:
        if e.status == ExpenseStatus.CANCELLED:
            continue
        if e.status == ExpenseStatus.PENDING_APPROVAL:
            summary.expenses_awaiting_approval += 1
        if (e.expense_date.year, e.expense_date.month) == (today.year, today.month):
            bucket(e.currency).expenses_this_month += e.total
        if e.payment_status == PaymentStatus.UNPAID:
            bucket(e.currency).unpaid_expenses += e.total

    bucket(base)  # always show the organisation's own currency, even when empty
    summary.currencies = sorted(figures.values(), key=lambda f: (f.currency != base, f.currency))
    return summary
