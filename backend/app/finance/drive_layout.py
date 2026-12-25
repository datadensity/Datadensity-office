"""Where each file belongs in an organisation's Drive folder (D-044). Pure rules.

    Datadensity office — <organisation>/
      Datadensity office Finance DB         the live spreadsheet stays at the top
      Inbox/                         documents not linked to a record yet
      Customers/<customer>/          documents linked to an invoice, and invoice PDFs
      Vendors/<vendor>/              documents linked to an expense with a vendor
      Miscellaneous expenses/        documents linked to an expense without one
      Other documents/               archived, or read as "other"
      Backups/                       spreadsheet backups and replaced spreadsheets

A folder is identified by a key, not its name, so renaming a customer renames
its folder instead of starting a new one.
"""

import re
from dataclasses import dataclass
from uuid import UUID

from app.documents.extraction import DocumentType
from app.models.contacts import Customer, Vendor
from app.models.documents import Document, DocumentStatus, LinkedEntity, ProcessingStatus
from app.models.expenses import Expense
from app.models.invoices import Invoice, InvoiceStatus

MAX_NAME = 100


@dataclass(frozen=True)
class Folder:
    key: str  # stable: "inbox", "customers", "customer:<id>", ...
    name: str
    parent: str | None  # key of the parent folder; None = the organisation's folder


INBOX = Folder("inbox", "Inbox", None)
CUSTOMERS = Folder("customers", "Customers", None)
VENDORS = Folder("vendors", "Vendors", None)
MISCELLANEOUS = Folder("miscellaneous", "Miscellaneous expenses", None)
OTHER = Folder("other", "Other documents", None)
BACKUPS = Folder("backups", "Backups", None)
TOP_LEVEL = (INBOX, CUSTOMERS, VENDORS, MISCELLANEOUS, OTHER, BACKUPS)

# Invoices that exist as far as the customer is concerned get a PDF in Drive.
FILED_INVOICE_STATUSES = frozenset(
    {
        InvoiceStatus.APPROVED,
        InvoiceStatus.SENT,
        InvoiceStatus.PARTIALLY_PAID,
        InvoiceStatus.PAID,
        InvoiceStatus.CANCELLED,
    }
)


def folder_name(name: str, fallback: str) -> str:
    """A name Drive and every desktop sync client accept."""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:MAX_NAME].rstrip(" .") or fallback


def customer_folder(customer: Customer) -> Folder:
    return Folder(f"customer:{customer.id}", folder_name(customer.name, "Customer"), "customers")


def vendor_folder(vendor: Vendor) -> Folder:
    return Folder(f"vendor:{vendor.id}", folder_name(vendor.name, "Vendor"), "vendors")


@dataclass(frozen=True)
class Books:
    """The records that decide placement."""

    documents: list[Document]
    invoices: list[Invoice]
    expenses: list[Expense]
    customers: list[Customer]
    vendors: list[Vendor]


@dataclass(frozen=True)
class InvoiceFile:
    invoice: Invoice
    customer: Customer
    folder: Folder


@dataclass(frozen=True)
class Layout:
    folders: list[Folder]  # parents before children
    documents: dict[str, Folder]  # Drive file id -> folder
    invoices: list[InvoiceFile]  # invoices whose PDF belongs in Drive


def plan(books: Books) -> Layout:
    customers = {c.id: c for c in books.customers}
    vendors = {v.id: v for v in books.vendors}
    invoices = {i.id: i for i in books.invoices}
    expenses = {e.id: e for e in books.expenses}
    parties: dict[str, Folder] = {}

    def for_customer(customer_id: UUID | None) -> Folder | None:
        c = customers.get(customer_id) if customer_id else None
        if c is None:
            return None
        return parties.setdefault(f"customer:{c.id}", customer_folder(c))

    def for_document(doc: Document) -> Folder:
        if doc.status == DocumentStatus.ARCHIVED:
            return OTHER
        if doc.linked_entity == LinkedEntity.INVOICE and doc.linked_id:
            invoice = invoices.get(doc.linked_id)
            return (for_customer(invoice.customer_id) if invoice else None) or OTHER
        if doc.linked_entity == LinkedEntity.EXPENSE and doc.linked_id:
            expense = expenses.get(doc.linked_id)
            if expense is None:
                return OTHER
            vendor = vendors.get(expense.vendor_id) if expense.vendor_id else None
            if vendor is None:
                return MISCELLANEOUS
            return parties.setdefault(f"vendor:{vendor.id}", vendor_folder(vendor))
        read = doc.processing_status == ProcessingStatus.NEEDS_REVIEW
        if read and doc.category == DocumentType.OTHER:
            return OTHER
        return INBOX

    placed = {d.drive_file_id: for_document(d) for d in books.documents if d.drive_file_id}
    filed: list[InvoiceFile] = []
    for invoice in books.invoices:
        if invoice.status not in FILED_INVOICE_STATUSES:
            continue
        folder = for_customer(invoice.customer_id)
        if folder is not None:
            filed.append(InvoiceFile(invoice, customers[invoice.customer_id], folder))
    folders = list(TOP_LEVEL) + sorted(parties.values(), key=lambda f: (f.parent or "", f.name))
    return Layout(folders=folders, documents=placed, invoices=filed)
