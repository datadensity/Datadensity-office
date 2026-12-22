"""Cross-record consistency of an organisation's books (plan §11, integrity checks).

`storage/integrity.py` checks each row on its own (ids, hashes, versions). This
checks what rows say about each other, which a spreadsheet cannot enforce:
references point at records that exist, and each invoice's and expense's
totals equal its current lines. Pure: it is given the records and reports.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.models.accounting import SyncRecord
from app.models.approvals import ApprovalRequest
from app.models.contacts import Customer, Vendor
from app.models.documents import Document
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.lines import ExpenseItem, InvoiceItem, LineItem


@dataclass(frozen=True)
class Inconsistency:
    tab: str
    record_id: UUID
    problem: str


@dataclass(frozen=True)
class Books:
    customers: Sequence[Customer]
    vendors: Sequence[Vendor]
    invoices: Sequence[Invoice]
    invoice_items: Sequence[InvoiceItem]
    expenses: Sequence[Expense]
    expense_items: Sequence[ExpenseItem]
    documents: Sequence[Document]
    approvals: Sequence[ApprovalRequest]
    accounting: Sequence[SyncRecord]


def check_consistency(books: Books) -> list[Inconsistency]:
    customers = _ids(books.customers)
    vendors = _ids(books.vendors)
    invoices = _ids(books.invoices)
    expenses = _ids(books.expenses)
    documents = _ids(books.documents)
    by_kind = {
        "customer": customers,
        "vendor": vendors,
        "invoice": invoices,
        "expense": expenses,
    }
    found: list[Inconsistency] = []

    def add(tab: str, record_id: UUID, problem: str) -> None:
        found.append(Inconsistency(tab, record_id, problem))

    invoice_lines = _current_lines(books.invoice_items, lambda i: i.invoice_id)
    for inv in books.invoices:
        if inv.customer_id not in customers:
            add("Invoices", inv.id, "Its customer does not exist")
        if inv.document_id and inv.document_id not in documents:
            add("Invoices", inv.id, "Its source document does not exist")
        _check_totals(
            add, "Invoices", inv.id, inv, invoice_lines.get((inv.id, inv.line_set_id), [])
        )

    expense_lines = _current_lines(books.expense_items, lambda i: i.expense_id)
    for exp in books.expenses:
        if exp.vendor_id and exp.vendor_id not in vendors:
            add("Expenses", exp.id, "Its vendor does not exist")
        if exp.document_id and exp.document_id not in documents:
            add("Expenses", exp.id, "Its receipt document does not exist")
        _check_totals(
            add, "Expenses", exp.id, exp, expense_lines.get((exp.id, exp.line_set_id), [])
        )

    for item in books.invoice_items:
        if item.invoice_id not in invoices:
            add("InvoiceItems", item.id, "Line of an invoice that does not exist")
    for item in books.expense_items:
        if item.expense_id not in expenses:
            add("ExpenseItems", item.id, "Line of an expense that does not exist")

    for doc in books.documents:
        if doc.linked_entity and doc.linked_id and doc.linked_id not in by_kind[doc.linked_entity]:
            add("Documents", doc.id, f"Linked to a {doc.linked_entity} that does not exist")
    for request in books.approvals:
        if request.entity_id not in by_kind[request.entity]:
            add("Approvals", request.id, f"About a {request.entity} that does not exist")
    for row in books.accounting:
        if row.entity_id not in by_kind[row.entity]:
            add("AccountingSync", row.id, f"Maps a {row.entity} that does not exist")
    return found


def _ids(records: Iterable[object]) -> set[UUID]:
    return {r.id for r in records}  # type: ignore[attr-defined]


def _current_lines[L: LineItem](items: Sequence[L], parent_of) -> dict[tuple[UUID, UUID], list[L]]:
    grouped: dict[tuple[UUID, UUID], list[L]] = defaultdict(list)
    for item in items:
        grouped[(parent_of(item), item.line_set_id)].append(item)
    return grouped


def _check_totals(add, tab: str, record_id: UUID, header, lines: Sequence[LineItem]) -> None:
    if not lines:
        add(tab, record_id, "Has no lines")
        return
    subtotal = sum((line.line_subtotal for line in lines), Decimal(0))
    tax = sum((line.line_tax for line in lines), Decimal(0))
    if subtotal != header.subtotal or tax != header.tax_total:
        add(tab, record_id, "Totals do not match its lines")
    elif header.total != subtotal + tax:
        add(tab, record_id, "Total is not subtotal plus tax")
