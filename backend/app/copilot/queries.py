"""Answering questions from the books (plan §6.5).

The model only picks a topic and filters (understanding.py); these fixed,
read-only functions compute the answer from actual records, with the same
definitions as the overview (finance/lifecycle.py, services/finance/summary.py).
Amounts are never added across currencies. Pure: the books are passed in.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.copilot.understanding import Topic, Understanding
from app.documents.review import match_contact, parse_date
from app.finance.banking import balance
from app.finance.lifecycle import PAYABLE, display_status, is_overdue
from app.finance.matching import ContactKeys
from app.finance.money import ZERO
from app.models.banking import AccountStatus, BankAccount, BankTransaction
from app.models.contacts import Contact
from app.models.expenses import Expense, ExpenseStatus, PaymentStatus
from app.models.invoices import Invoice, InvoiceStatus

MAX_ROWS = 50
_NOT_INVOICED = frozenset({InvoiceStatus.DRAFT, InvoiceStatus.PENDING_APPROVAL})

ColumnKind = Literal["text", "date", "money", "number", "status"]


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: ColumnKind = "text"


@dataclass(frozen=True)
class Row:
    cells: dict[str, str]  # money cells use the row's "currency" cell
    href: str | None = None


@dataclass(frozen=True)
class Figure:
    label: str
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class QueryResult:
    topic: Topic
    title: str
    columns: list[Column]
    rows: list[Row]
    count: int  # before the MAX_ROWS cut
    figures: list[Figure] = field(default_factory=list)  # totals, per currency
    period: tuple[date, date] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def truncated(self) -> bool:
        return self.count > len(self.rows)


@dataclass(frozen=True)
class Books:
    customers: Sequence[Contact]
    vendors: Sequence[Contact]
    invoices: Sequence[Invoice]
    expenses: Sequence[Expense]
    accounts: Sequence[BankAccount] = ()
    transactions: Sequence[BankTransaction] = ()


# --- Helpers ------------------------------------------------------------------------------


def _money(value: Decimal) -> str:
    return str(value)


def _sum_by_currency[T](
    label: str, items: Iterable[T], currency: Callable[[T], str], amount: Callable[[T], Decimal]
) -> list[Figure]:
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for item in items:
        totals[currency(item)] += amount(item)
    return [Figure(label, c, totals[c]) for c in sorted(totals)]


def _period(
    u: Understanding, today: date, notes: list[str], *, default_month: bool
) -> tuple[date, date] | None:
    def read(text: str, what: str) -> date | None:
        try:
            return parse_date(text)
        except ValueError:
            notes.append(f"Ignored the {what} '{text}': not a date.")
            return None

    start, end = read(u.date_from, "start date"), read(u.date_to, "end date")
    if start is None and end is None:
        return (today.replace(day=1), today) if default_month else None
    start = start or date.min
    end = end or today
    if end < start:
        start, end = end, start
    return start, end


def _within(day: date, period: tuple[date, date] | None) -> bool:
    return period is None or period[0] <= day <= period[1]


def _contact_filter(
    name: str, contacts: Sequence[Contact], kind: str, notes: list[str]
) -> tuple[bool, UUID | None]:
    """(filtering?, contact id). A name that matches nobody filters to nothing."""
    if not name.strip():
        return False, None
    match = match_contact(ContactKeys(name), contacts)
    if match is None:
        notes.append(f"No {kind} named '{name}'.")
        return True, None
    if not match.exact:
        notes.append(f"Showing {match.name} (closest match to '{name}').")
    return True, match.id


def _names(contacts: Sequence[Contact]) -> dict[UUID, str]:
    return {c.id: c.name for c in contacts}


def _result(
    topic: Topic, title: str, columns: list[Column], rows: list[Row], **kw: object
) -> QueryResult:
    return QueryResult(topic, title, columns, rows[:MAX_ROWS], len(rows), **kw)  # type: ignore[arg-type]


# --- Invoices -----------------------------------------------------------------------------

_INVOICE_COLUMNS = [
    Column("number", "Invoice"),
    Column("customer", "Customer"),
    Column("due_date", "Due", "date"),
    Column("status", "Status", "status"),
    Column("balance", "Balance", "money"),
]


def _invoice_row(i: Invoice, customers: dict[UUID, str], today: date) -> Row:
    return Row(
        {
            "number": i.invoice_number,
            "customer": customers.get(i.customer_id, "Unknown customer"),
            "issue_date": i.issue_date.isoformat(),
            "due_date": i.due_date.isoformat(),
            "status": display_status(i, today).value,
            "total": _money(i.total),
            "paid": _money(i.amount_paid),
            "balance": _money(i.balance),
            "days_overdue": str(max((today - i.due_date).days, 0)),
            "currency": i.currency,
        },
        href=f"/invoices/{i.id}",
    )


def _overdue(u: Understanding, b: Books, today: date) -> QueryResult:
    notes: list[str] = []
    filtering, customer = _contact_filter(u.customer_name, b.customers, "customer", notes)
    found = sorted(
        (
            i
            for i in b.invoices
            if is_overdue(i, today) and (not filtering or i.customer_id == customer)
        ),
        key=lambda i: i.due_date,
    )
    names = _names(b.customers)
    columns = [*_INVOICE_COLUMNS[:3], Column("days_overdue", "Days late", "number")]
    return _result(
        Topic.OVERDUE_INVOICES,
        "Overdue invoices",
        [*columns, _INVOICE_COLUMNS[4]],
        [_invoice_row(i, names, today) for i in found],
        figures=_sum_by_currency("Overdue", found, lambda i: i.currency, lambda i: i.balance),
        notes=notes,
    )


def _outstanding(u: Understanding, b: Books, today: date) -> QueryResult:
    notes: list[str] = []
    filtering, customer = _contact_filter(u.customer_name, b.customers, "customer", notes)
    found = sorted(
        (
            i
            for i in b.invoices
            if i.status in PAYABLE and (not filtering or i.customer_id == customer)
        ),
        key=lambda i: i.due_date,
    )
    names = _names(b.customers)
    return _result(
        Topic.OUTSTANDING_INVOICES,
        "Outstanding invoices",
        _INVOICE_COLUMNS,
        [_invoice_row(i, names, today) for i in found],
        figures=_sum_by_currency("Outstanding", found, lambda i: i.currency, lambda i: i.balance),
        notes=notes,
    )


def _customer_balances(u: Understanding, b: Books, today: date) -> QueryResult:
    groups: dict[tuple[UUID, str], list[Invoice]] = defaultdict(list)
    for i in b.invoices:
        if i.status in PAYABLE:
            groups[(i.customer_id, i.currency)].append(i)
    names = _names(b.customers)
    rows = []
    for (customer_id, currency), invoices in sorted(
        groups.items(), key=lambda kv: -sum((i.balance for i in kv[1]), ZERO)
    ):
        overdue = sum((i.balance for i in invoices if is_overdue(i, today)), ZERO)
        rows.append(
            Row(
                {
                    "customer": names.get(customer_id, "Unknown customer"),
                    "invoices": str(len(invoices)),
                    "overdue": _money(overdue),
                    "balance": _money(sum((i.balance for i in invoices), ZERO)),
                    "currency": currency,
                },
                href=f"/contacts/customers/{customer_id}",
            )
        )
    payable = [i for i in b.invoices if i.status in PAYABLE]
    return _result(
        Topic.CUSTOMER_BALANCES,
        "Customers with outstanding invoices",
        [
            Column("customer", "Customer"),
            Column("invoices", "Invoices", "number"),
            Column("overdue", "Overdue", "money"),
            Column("balance", "Outstanding", "money"),
        ],
        rows,
        figures=_sum_by_currency("Outstanding", payable, lambda i: i.currency, lambda i: i.balance),
    )


def _invoices(u: Understanding, b: Books, today: date) -> QueryResult:
    notes: list[str] = []
    filtering, customer = _contact_filter(u.customer_name, b.customers, "customer", notes)
    period = _period(u, today, notes, default_month=False)
    number = u.invoice_number.strip().casefold()
    status = u.invoice_status.strip().upper()
    found = sorted(
        (
            i
            for i in b.invoices
            if (not filtering or i.customer_id == customer)
            and (not number or number in i.invoice_number.casefold())
            and (not status or display_status(i, today).value == status)
            and _within(i.issue_date, period)
        ),
        key=lambda i: (i.issue_date, i.invoice_number),
        reverse=True,
    )
    names = _names(b.customers)
    return _result(
        Topic.INVOICES,
        "Invoices",
        [
            Column("number", "Invoice"),
            Column("customer", "Customer"),
            Column("issue_date", "Issued", "date"),
            Column("status", "Status", "status"),
            Column("total", "Total", "money"),
            Column("balance", "Balance", "money"),
        ],
        [_invoice_row(i, names, today) for i in found],
        figures=_sum_by_currency("Total", found, lambda i: i.currency, lambda i: i.total),
        period=period,
        notes=notes,
    )


def _revenue(u: Understanding, b: Books, today: date) -> QueryResult:
    """Invoiced = approved or later (not cancelled), by issue date."""
    notes: list[str] = []
    filtering, customer = _contact_filter(u.customer_name, b.customers, "customer", notes)
    period = _period(u, today, notes, default_month=True)
    found = sorted(
        (
            i
            for i in b.invoices
            if i.status not in _NOT_INVOICED
            and i.status != InvoiceStatus.CANCELLED
            and _within(i.issue_date, period)
            and (not filtering or i.customer_id == customer)
        ),
        key=lambda i: i.issue_date,
        reverse=True,
    )
    names = _names(b.customers)
    currency = lambda i: i.currency  # noqa: E731
    return _result(
        Topic.REVENUE,
        "Revenue invoiced",
        [
            Column("number", "Invoice"),
            Column("customer", "Customer"),
            Column("issue_date", "Issued", "date"),
            Column("status", "Status", "status"),
            Column("total", "Total", "money"),
            Column("paid", "Paid", "money"),
        ],
        [_invoice_row(i, names, today) for i in found],
        figures=[
            *_sum_by_currency("Invoiced", found, currency, lambda i: i.total),
            *_sum_by_currency("Received", found, currency, lambda i: i.amount_paid),
        ],
        period=period,
        notes=notes,
    )


# --- Expenses -----------------------------------------------------------------------------


def _expense_row(e: Expense, vendors: dict[UUID, str]) -> Row:
    return Row(
        {
            "date": e.expense_date.isoformat(),
            "vendor": vendors.get(e.vendor_id, "Unknown vendor") if e.vendor_id else "—",
            "category": e.category,
            "description": e.description or "",
            "status": e.status.value,
            "payment": e.payment_status.value,
            "total": _money(e.total),
            "currency": e.currency,
        },
        href=f"/expenses/{e.id}",
    )


def _expenses(u: Understanding, b: Books, today: date) -> QueryResult:
    notes: list[str] = []
    filtering, vendor = _contact_filter(u.vendor_name, b.vendors, "vendor", notes)
    period = _period(u, today, notes, default_month=True)
    category = u.expense_category.strip()
    found = sorted(
        (
            e
            for e in b.expenses
            if e.status != ExpenseStatus.CANCELLED
            and _within(e.expense_date, period)
            and (not filtering or e.vendor_id == vendor)
            and (not category or e.category == category)
            and (not u.payment_status or e.payment_status.value == u.payment_status)
        ),
        key=lambda e: e.expense_date,
        reverse=True,
    )
    names = _names(b.vendors)
    return _result(
        Topic.EXPENSES,
        f"{category} expenses" if category else "Expenses",
        [
            Column("date", "Date", "date"),
            Column("vendor", "Vendor"),
            Column("category", "Category"),
            Column("payment", "Payment", "status"),
            Column("total", "Total", "money"),
        ],
        [_expense_row(e, names) for e in found],
        figures=_sum_by_currency("Spent", found, lambda e: e.currency, lambda e: e.total),
        period=period,
        notes=notes,
    )


def _unpaid(e: Expense) -> bool:
    return e.status != ExpenseStatus.CANCELLED and e.payment_status == PaymentStatus.UNPAID


def _owed_to_vendors(u: Understanding, b: Books, today: date) -> QueryResult:
    notes: list[str] = []
    filtering, vendor = _contact_filter(u.vendor_name, b.vendors, "vendor", notes)
    unpaid = [e for e in b.expenses if _unpaid(e) and (not filtering or e.vendor_id == vendor)]
    groups: dict[tuple[UUID | None, str], list[Expense]] = defaultdict(list)
    for e in unpaid:
        groups[(e.vendor_id, e.currency)].append(e)
    names = _names(b.vendors)
    rows = []
    for (vendor_id, currency), expenses in sorted(
        groups.items(), key=lambda kv: -sum((e.total for e in kv[1]), ZERO)
    ):
        rows.append(
            Row(
                {
                    "vendor": names.get(vendor_id, "Unknown vendor") if vendor_id else "No vendor",
                    "expenses": str(len(expenses)),
                    "oldest": min(e.expense_date for e in expenses).isoformat(),
                    "owed": _money(sum((e.total for e in expenses), ZERO)),
                    "currency": currency,
                },
                href=f"/contacts/vendors/{vendor_id}" if vendor_id else None,
            )
        )
    return _result(
        Topic.OWED_TO_VENDORS,
        "Owed to vendors",
        [
            Column("vendor", "Vendor"),
            Column("expenses", "Unpaid expenses", "number"),
            Column("oldest", "Oldest", "date"),
            Column("owed", "Owed", "money"),
        ],
        rows,
        figures=_sum_by_currency("Owed", unpaid, lambda e: e.currency, lambda e: e.total),
        notes=notes,
    )


# --- Overview -----------------------------------------------------------------------------


def _overview(u: Understanding, b: Books, today: date) -> QueryResult:
    month = (today.year, today.month)
    live = [e for e in b.expenses if e.status != ExpenseStatus.CANCELLED]
    payable = [i for i in b.invoices if i.status in PAYABLE]
    overdue = [i for i in b.invoices if is_overdue(i, today)]
    this_month = [e for e in live if (e.expense_date.year, e.expense_date.month) == month]
    unpaid = [e for e in live if e.payment_status == PaymentStatus.UNPAID]

    def inv(i: Invoice) -> str:
        return i.currency

    def exp(e: Expense) -> str:
        return e.currency

    figures = [
        *_sum_by_currency("To receive", payable, inv, lambda i: i.balance),
        *_sum_by_currency("Overdue", overdue, inv, lambda i: i.balance),
        *_sum_by_currency("Spent this month", this_month, exp, lambda e: e.total),
        *_sum_by_currency("Owed to vendors", unpaid, exp, lambda e: e.total),
    ]
    return QueryResult(
        Topic.OVERVIEW,
        "Overview",
        [],
        [],  # the figures are the answer
        len(figures),
        figures=figures,
        notes=[
            f"{len(overdue)} overdue invoice(s); "
            f"{sum(1 for i in b.invoices if i.status == InvoiceStatus.DRAFT)} draft invoice(s)."
        ],
    )


# --- Bank and cash ------------------------------------------------------------------------


def _bank_balances(u: Understanding, b: Books, today: date) -> QueryResult:
    active = [a for a in b.accounts if a.status == AccountStatus.ACTIVE]
    rows = [
        Row(
            {
                "account": a.name,
                "kind": a.kind.value.lower(),
                "balance": _money(balance(a, b.transactions).balance),
                "currency": a.currency,
            },
            href=f"/banking/accounts/{a.id}",
        )
        for a in active
    ]
    return _result(
        Topic.BANK_BALANCES,
        "Bank and cash balances",
        [
            Column("account", "Account"),
            Column("kind", "Kind"),
            Column("balance", "Balance", "money"),
        ],
        rows,
        figures=_sum_by_currency(
            "Total", active, lambda a: a.currency, lambda a: balance(a, b.transactions).balance
        ),
        notes=[] if active else ["No bank or cash accounts yet. Add them under Banking."],
    )


_RUNNERS: dict[Topic, Callable[[Understanding, Books, date], QueryResult]] = {
    Topic.OVERDUE_INVOICES: _overdue,
    Topic.OUTSTANDING_INVOICES: _outstanding,
    Topic.CUSTOMER_BALANCES: _customer_balances,
    Topic.OWED_TO_VENDORS: _owed_to_vendors,
    Topic.EXPENSES: _expenses,
    Topic.REVENUE: _revenue,
    Topic.INVOICES: _invoices,
    Topic.OVERVIEW: _overview,
    Topic.BANK_BALANCES: _bank_balances,
}


def run_query(u: Understanding, books: Books, today: date) -> QueryResult | None:
    """The records answering `u`, or None when its topic is not one we answer."""
    runner = _RUNNERS.get(u.topic)
    return runner(u, books, today) if runner else None


# --- For the model ------------------------------------------------------------------------


def findings(result: QueryResult, limit: int = 20) -> str:
    """The result as plain text for phrasing an answer: nothing else is shown to the model."""
    lines = [f"{result.title}: {result.count} record(s)."]
    if result.period:
        start, end = result.period
        lines.append(f"Period: {'beginning' if start == date.min else start} to {end}.")
    lines += [f"{f.label} ({f.currency}): {f.amount}" for f in result.figures]
    lines += result.notes
    keys = [c.key for c in result.columns]
    for row in result.rows[:limit]:
        cells = [f"{k}={row.cells.get(k, '')}" for k in keys]
        lines.append("- " + "; ".join([*cells, f"currency={row.cells.get('currency', '')}"]))
    if result.count > limit:
        lines.append(f"(and {result.count - limit} more not listed)")
    return "\n".join(lines)
