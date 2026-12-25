"""From Datadensity office records to accounting documents (pure).

What is sent: invoices once they are approved (approved, sent, part paid or
paid), expenses once approved, and the customers and vendors they name. What
is voided: those documents when they are cancelled afterwards. Lines keep
their quantities and prices; each line's tax rate is matched to one of the
provider's tax rates with the same percentage, so the totals agree.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

from app.accounting.adapter import (
    AccountingDocument,
    ContactData,
    DocumentKind,
    DocumentLine,
    LedgerAccount,
    PostAs,
    TaxRate,
)
from app.models.contacts import Contact
from app.models.expenses import Expense, ExpenseStatus
from app.models.invoices import Invoice, InvoiceStatus
from app.models.lines import LineItem

# Invoices that belong in the books (same set as "invoiced revenue", D-032).
SYNCABLE_INVOICES = frozenset(
    {
        InvoiceStatus.APPROVED,
        InvoiceStatus.SENT,
        InvoiceStatus.PARTIALLY_PAID,
        InvoiceStatus.PAID,
    }
)
SYNCABLE_EXPENSES = frozenset({ExpenseStatus.APPROVED})

# A bill must name a supplier; expenses recorded without one go to this contact.
UNKNOWN_VENDOR = "Unspecified vendor (Datadensity office)"


class MappingError(Exception):
    """The record can't be expressed in the books until a person decides something."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class LedgerSettings:
    """Per organisation, chosen in Integrations (defaults picked at connect time).

    Syncing starts off (`enabled` False) so a person can check the accounts
    first. Only records dated on or after `sync_from` are sent, so history
    already in the books is not duplicated; move it earlier to send older ones.
    """

    enabled: bool = False
    sync_from: date | None = None
    sales_account: str | None = None
    expense_account: str | None = None
    category_accounts: dict[str, str] = field(default_factory=dict)
    post_as: PostAs = PostAs.DRAFT

    @classmethod
    def of(cls, data: dict) -> "LedgerSettings":
        since = data.get("sync_from")
        return cls(
            enabled=bool(data.get("enabled")),
            sync_from=date.fromisoformat(since) if since else None,
            sales_account=data.get("sales_account") or None,
            expense_account=data.get("expense_account") or None,
            category_accounts=dict(data.get("category_accounts") or {}),
            post_as=PostAs(data.get("post_as") or PostAs.DRAFT),
        )

    def data(self) -> dict:
        return {
            "enabled": self.enabled,
            "sync_from": self.sync_from.isoformat() if self.sync_from else None,
            "sales_account": self.sales_account,
            "expense_account": self.expense_account,
            "category_accounts": dict(sorted(self.category_accounts.items())),
            "post_as": self.post_as.value,
        }

    def covers(self, record: Invoice | Expense) -> bool:
        """Dated on or after `sync_from`."""
        if self.sync_from is None:
            return True
        day = record.issue_date if isinstance(record, Invoice) else record.expense_date
        return day >= self.sync_from


def default_settings(accounts: Sequence[LedgerAccount], today: date) -> LedgerSettings:
    """Sensible first choices: Xero's standard "200 Sales" and "400 General
    expenses" (or 429) when present, else the first account of each kind."""

    def pick(preferred: tuple[str, ...], kind: str) -> str | None:
        usable = [a for a in accounts if getattr(a, kind)]
        for code in preferred:
            if any(a.code == code for a in usable):
                return code
        return usable[0].code if usable else None

    return LedgerSettings(
        sync_from=today,
        sales_account=pick(("200",), "revenue"),
        expense_account=pick(("429", "400"), "expense"),
    )


def syncable(record: Invoice | Expense) -> bool:
    if isinstance(record, Invoice):
        return record.status in SYNCABLE_INVOICES
    return record.status in SYNCABLE_EXPENSES


def cancelled(record: Invoice | Expense) -> bool:
    return record.status in (InvoiceStatus.CANCELLED, ExpenseStatus.CANCELLED)


def contact_data(contact: Contact | None) -> ContactData:
    if contact is None:
        return ContactData(name=UNKNOWN_VENDOR)
    return ContactData(
        name=contact.name.strip(), email=contact.email, phone=contact.phone, tax_id=contact.tax_id
    )


def tax_code(rate: Decimal, kind: DocumentKind, rates: Sequence[TaxRate]) -> str:
    """The provider's tax rate with this percentage that applies to sales (or
    costs). Ties go to the lowest code, so the choice is stable."""
    wanted = rate.normalize()
    matches = sorted(
        (
            r
            for r in rates
            if r.rate.normalize() == wanted
            and (r.revenue if kind == DocumentKind.SALE else r.expense)
        ),
        key=lambda r: r.code,
    )
    if not matches:
        side = "sales" if kind == DocumentKind.SALE else "purchases"
        raise MappingError(
            f"The accounting software has no tax rate of {_percent(rate)} for {side}. "
            "Add one there, then retry."
        )
    return matches[0].code


def sale_document(
    invoice: Invoice,
    lines: Sequence[LineItem],
    *,
    contact_id: str,
    settings: LedgerSettings,
    rates: Sequence[TaxRate],
) -> AccountingDocument:
    if not settings.sales_account:
        raise MappingError("Choose the sales account for invoices in Integrations.")
    return AccountingDocument(
        kind=DocumentKind.SALE,
        contact_id=contact_id,
        number=invoice.invoice_number,
        reference=None,
        issue_date=invoice.issue_date,
        due_date=invoice.due_date,
        currency=invoice.currency,
        lines=_lines(lines, settings.sales_account, DocumentKind.SALE, rates),
        post_as=settings.post_as,
    )


def bill_document(
    expense: Expense,
    lines: Sequence[LineItem],
    *,
    contact_id: str,
    settings: LedgerSettings,
    rates: Sequence[TaxRate],
) -> AccountingDocument:
    account = settings.category_accounts.get(expense.category) or settings.expense_account
    if not account:
        raise MappingError("Choose the expense account for expenses in Integrations.")
    return AccountingDocument(
        kind=DocumentKind.BILL,
        contact_id=contact_id,
        number=expense.reference,
        reference=expense.description,
        issue_date=expense.expense_date,
        # Expenses carry no due date; an approved bill must have one.
        due_date=expense.expense_date,
        currency=expense.currency,
        lines=_lines(lines, account, DocumentKind.BILL, rates),
        post_as=settings.post_as,
    )


def _lines(
    lines: Sequence[LineItem], account: str, kind: DocumentKind, rates: Sequence[TaxRate]
) -> list[DocumentLine]:
    if not lines:
        raise MappingError("The record has no lines to send.")
    return [
        DocumentLine(
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            account_code=account,
            tax_code=tax_code(line.tax_rate, kind, rates),
        )
        for line in sorted(lines, key=lambda i: i.position)
    ]


def idempotency_key(organization_id: UUID, entity: str, record_id: UUID, failures: int) -> str:
    """Stable for every retry of the same request; a new one after a refusal."""
    raw = f"{organization_id}:{entity}:{record_id}:{failures}"
    return "lp-" + hashlib.sha256(raw.encode()).hexdigest()[:48]


def _percent(rate: Decimal) -> str:
    return f"{rate.normalize():f}%"
