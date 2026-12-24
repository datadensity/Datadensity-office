"""Turning an understood instruction into a draft record (plan §6.3, §6.4).

The backend resolves the customer or vendor, calculates the amounts with the
same rules as every other record (finance/money.py), validates, and returns a
`Draft`: the exact request body the finance API will receive if a person
confirms it, plus what it decided and what is still missing. Pure: the books
are passed in.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from app.copilot.understanding import Understanding
from app.core.errors import DomainValidationError
from app.documents.review import match_contact, parse_amount, parse_date
from app.finance.banking import default_account, match_account
from app.finance.categories import EXPENSE_CATEGORIES
from app.finance.currency import is_currency
from app.finance.lifecycle import PAYABLE
from app.finance.matching import ContactKeys
from app.finance.money import HUNDRED, ZERO, LineInput, Totals, calculate
from app.models.banking import BankAccount
from app.models.contacts import Contact
from app.models.invoices import Invoice, InvoiceStatus
from app.models.lines import LineItem
from app.services.finance.inputs import EMAIL_RE

_FOUR_PLACES = Decimal("0.0001")


def _plain(value: Decimal) -> str:
    """'25000', '0.5', never '2.5E+4'."""
    return f"{value.normalize():f}"


class DraftKind(StrEnum):
    INVOICE = "invoice"
    EXPENSE = "expense"
    CUSTOMER = "customer"
    VENDOR = "vendor"
    INVOICE_UPDATE = "invoice_update"
    PAYMENT = "payment"  # a payment received on an invoice (D-047)


@dataclass(frozen=True)
class NewContact:
    """A customer or vendor to create first; its id then fills the draft."""

    kind: Literal["customers", "vendors"]
    name: str


@dataclass(frozen=True)
class Draft:
    kind: DraftKind
    title: str
    values: dict[str, Any]  # the finance API request body (without document/ids to fill)
    currency: str | None = None
    totals: Totals | None = None
    new_contact: NewContact | None = None
    target_id: UUID | None = None  # the record an update applies to
    notes: list[str] = field(default_factory=list)  # what the backend decided
    problems: list[str] = field(default_factory=list)  # must be fixed before confirming

    @property
    def ready(self) -> bool:
        return not self.problems

    def data(self) -> dict[str, Any]:
        """JSON form, as the copilot API returns it and the Messages tab keeps it."""
        t = self.totals
        return {
            "kind": self.kind.value,
            "title": self.title,
            "ready": self.ready,
            "values": self.values,
            "currency": self.currency,
            "totals": {
                "subtotal": str(t.subtotal),
                "tax_total": str(t.tax_total),
                "total": str(t.total),
            }
            if t
            else None,
            "new_contact": {"kind": self.new_contact.kind, "name": self.new_contact.name}
            if self.new_contact
            else None,
            "target_id": str(self.target_id) if self.target_id else None,
            "notes": list(self.notes),
            "problems": list(self.problems),
        }


# --- Shared pieces ----------------------------------------------------------------------


def _amount(text: str, what: str, problems: list[str]) -> Decimal | None:
    try:
        return parse_amount(text)
    except ValueError:
        problems.append(f"Couldn't read the {what} '{text}' as a number.")
        return None


def _date(text: str, what: str, problems: list[str]) -> date | None:
    try:
        return parse_date(text)
    except ValueError:
        problems.append(f"Couldn't read the {what} '{text}' as a date.")
        return None


def _whole(text: str, what: str, problems: list[str]) -> int | None:
    text = text.strip()
    if not text:
        return None
    if not text.isdigit() or int(text) > 3650:
        problems.append(f"The {what} should be a whole number of days, not '{text}'.")
        return None
    return int(text)


def _currency(u: Understanding, fallback: str, problems: list[str]) -> str:
    code = u.currency.strip().upper()
    if code and not is_currency(code):
        problems.append(f"'{u.currency}' is not a currency code.")
        return fallback
    return code or fallback


def _lines(
    u: Understanding, default_description: str, notes: list[str], problems: list[str]
) -> list[LineInput]:
    """Line items from the instruction: its listed items, or one line for its amount."""
    default_rate = _amount(u.tax_rate, "tax rate", problems) or ZERO
    if u.items:
        lines = []
        for n, item in enumerate(u.items, start=1):
            qty = _amount(item.quantity, f"quantity of item {n}", problems) or Decimal(1)
            price = _amount(item.unit_price, f"price of item {n}", problems)
            rate = _amount(item.tax_rate, f"tax rate of item {n}", problems)
            if price is None:
                problems.append(f"Item {n} ({item.description or 'no description'}) has no price.")
                continue
            lines.append(
                LineInput(
                    item.description or default_description,
                    qty.quantize(_FOUR_PLACES),
                    price.quantize(_FOUR_PLACES),
                    (rate if rate is not None else default_rate).quantize(_FOUR_PLACES),
                )
            )
        return lines

    amount = _amount(u.amount, "amount", problems)
    if amount is None:
        if not u.amount.strip():
            problems.append("How much is it for? Give an amount.")
        return []
    price = amount
    if u.amount_includes_tax == "yes" and default_rate > 0:
        price = amount * HUNDRED / (HUNDRED + default_rate)
        notes.append(
            f"{amount} includes {_plain(default_rate)}% tax, so the price before tax is "
            f"{_plain(price.quantize(_FOUR_PLACES))}; the total may differ by a rounding cent."
        )
    elif u.amount_includes_tax == "unknown" and default_rate > 0:
        notes.append(f"Tax of {_plain(default_rate)}% is added on top of {amount}.")
    return [
        LineInput(
            u.description or default_description,
            Decimal(1),
            price.quantize(_FOUR_PLACES),
            default_rate.quantize(_FOUR_PLACES),
        )
    ]


def _line_values(lines: Sequence[LineInput]) -> list[dict[str, str]]:
    return [
        {
            "description": line.description[:500],
            "quantity": _plain(line.quantity),
            "unit_price": _plain(line.unit_price),
            "tax_rate": _plain(line.tax_rate),
        }
        for line in lines
    ]


def _totals(lines: list[LineInput], currency: str, problems: list[str]) -> Totals | None:
    if not lines:
        return None
    try:
        return calculate(lines, currency)[1]
    except DomainValidationError as exc:
        problems.append(exc.message)
        return None


def _resolve(
    name: str,
    email: str,
    contacts: Sequence[Contact],
    kind: Literal["customers", "vendors"],
    notes: list[str],
) -> tuple[Contact | None, NewContact | None]:
    """The existing contact `name` refers to, or a new one to create."""
    singular = kind[:-1]
    match = match_contact(ContactKeys(name, email or None), contacts)
    if match is None:
        notes.append(f"'{name}' is not one of your {kind} yet; confirming adds them.")
        return None, NewContact(kind, name)
    contact = next(c for c in contacts if c.id == match.id)
    if match.exact:
        notes.append(f"{singular.capitalize()}: {contact.name}.")
    else:
        notes.append(f"Using the existing {singular} '{contact.name}' (similar name to '{name}').")
    return contact, None


def _account(
    said: str,
    accounts: Sequence[BankAccount],
    currency: str,
    notes: list[str],
    problems: list[str],
) -> BankAccount | None:
    """The account money moved through (D-047). None, and nothing said, while
    the business has no accounts."""
    if not accounts:
        return None
    if said.strip():
        account = match_account(said, accounts)
        if account is None:
            names = ", ".join(a.name for a in accounts if a.status == "ACTIVE")
            problems.append(f"Which account is '{said}'? Your accounts: {names}.")
            return None
        notes.append(f"Account: {account.name}.")
    else:
        account = default_account(accounts)
        if account is None:
            problems.append("Which account did the money go through?")
            return None
        notes.append(f"Account: {account.name} (your default; say another to change it).")
    if account.currency != currency:
        problems.append(f"{account.name} holds {account.currency}, but this is in {currency}.")
    return account


# --- Drafts -------------------------------------------------------------------------------


def invoice_draft(
    u: Understanding,
    customers: Sequence[Contact],
    *,
    today: date,
    base_currency: str,
    default_terms_days: int,
) -> Draft:
    notes: list[str] = []
    problems: list[str] = []
    name = u.customer_name.strip()
    customer = new = None
    if name:
        customer, new = _resolve(name, u.contact_email, customers, "customers", notes)
    else:
        problems.append("Which customer is this invoice for?")

    currency = _currency(u, (customer and customer.currency) or base_currency, problems)
    lines = _lines(u, "Services", notes, problems)
    issued = _date(u.date, "date", problems) or today
    due = _date(u.due_date, "due date", problems)
    days = _whole(u.due_in_days, "due period", problems)
    if due is None and days is not None:
        due = issued + timedelta(days=days)
    if due is None:
        own = customer.payment_terms_days if customer else None
        terms = default_terms_days if own is None else own
        source = "default" if own is None else "the customer's"
        notes.append(f"Due in {terms} days ({source} payment terms).")
    elif due < issued:
        problems.append("The due date is before the issue date.")

    totals = _totals(lines, currency, problems)
    who = customer.name if customer else (name or "a customer")
    return Draft(
        kind=DraftKind.INVOICE,
        title=f"Draft invoice for {who}",
        values={
            "customer_id": str(customer.id) if customer else None,
            "invoice_number": u.invoice_number[:50] or None,
            "issue_date": issued.isoformat(),
            "due_date": due.isoformat() if due else None,
            "currency": currency,
            "notes": None,
            "lines": _line_values(lines),
        },
        currency=currency,
        totals=totals,
        new_contact=new,
        notes=notes,
        problems=problems,
    )


def expense_draft(
    u: Understanding,
    vendors: Sequence[Contact],
    *,
    today: date,
    base_currency: str,
    accounts: Sequence[BankAccount] = (),
) -> Draft:
    notes: list[str] = []
    problems: list[str] = []
    name = u.vendor_name.strip()
    vendor = new = None
    if name:
        vendor, new = _resolve(name, u.contact_email, vendors, "vendors", notes)

    currency = _currency(u, (vendor and vendor.currency) or base_currency, problems)
    lines = _lines(u, u.description or "Expense", notes, problems)
    spent = _date(u.date, "date", problems) or today
    category = u.expense_category if u.expense_category in EXPENSE_CATEGORIES else "Other"
    if category == "Other":
        notes.append("Category: Other. Change it before confirming if a better one fits.")
    # Naming the account it came out of says it is paid.
    paid = u.payment_status or ("PAID" if u.bank_account.strip() else "UNPAID")
    account = (
        _account(u.bank_account, accounts, currency, notes, problems) if paid == "PAID" else None
    )
    totals = _totals(lines, currency, problems)
    who = vendor.name if vendor else name
    return Draft(
        kind=DraftKind.EXPENSE,
        title=f"Draft expense{f' from {who}' if who else ''}",
        values={
            "vendor_id": str(vendor.id) if vendor else None,
            "expense_date": spent.isoformat(),
            "category": category,
            "description": u.description[:2000] or None,
            "reference": u.invoice_number[:50] or None,
            "currency": currency,
            "payment_status": paid,
            "payment_account_id": str(account.id) if account else None,
            "lines": _line_values(lines),
        },
        currency=currency,
        totals=totals,
        new_contact=new,
        notes=notes,
        problems=problems,
    )


def contact_draft(
    u: Understanding, kind: Literal["customers", "vendors"], contacts: Sequence[Contact]
) -> Draft:
    singular = kind[:-1]
    notes: list[str] = []
    problems: list[str] = []
    name = (u.customer_name if kind == "customers" else u.vendor_name).strip() or (
        u.vendor_name or u.customer_name
    ).strip()
    if not name:
        problems.append(f"What is the {singular}'s name?")
    else:
        keys = ContactKeys(name, u.contact_email or None, u.contact_tax_id or None)
        match = match_contact(keys, contacts)
        if match is not None:
            problems.append(
                f"'{match.name}' is already one of your {kind}"
                f"{'' if match.exact else ' (similar name)'}."
            )
    email = u.contact_email.strip()
    if email and not EMAIL_RE.match(email):
        problems.append(f"'{email}' is not a valid email address.")
    currency = u.currency.strip().upper()
    if currency and not is_currency(currency):
        problems.append(f"'{u.currency}' is not a currency code.")
    terms = _whole(u.payment_terms_days, "payment terms", problems)
    return Draft(
        kind=DraftKind.CUSTOMER if kind == "customers" else DraftKind.VENDOR,
        title=f"New {singular}: {name}" if name else f"New {singular}",
        values={
            "name": name[:200],
            "email": email or None,
            "phone": u.contact_phone[:50] or None,
            "tax_id": u.contact_tax_id[:50] or None,
            "currency": currency or None,
            "payment_terms_days": terms,
        },
        notes=notes,
        problems=problems,
    )


def find_invoice(number: str, invoices: Sequence[Invoice]) -> Invoice | None:
    key = number.strip().casefold()
    return next((i for i in invoices if key and i.invoice_number.casefold() == key), None)


def invoice_update_draft(
    u: Understanding, invoice: Invoice | None, lines: Sequence[LineItem]
) -> Draft:
    """New due date and/or notes for a draft invoice; everything else unchanged."""
    problems: list[str] = []
    notes: list[str] = []
    if invoice is None:
        number = u.invoice_number or "that number"
        return Draft(
            DraftKind.INVOICE_UPDATE,
            "Update invoice",
            {},
            problems=[f"No invoice {number} was found."],
        )
    if invoice.status != InvoiceStatus.DRAFT:
        problems.append(
            f"{invoice.invoice_number} is {invoice.status.value.replace('_', ' ').lower()}; "
            "only drafts can be changed."
        )
    due = _date(u.due_date, "due date", problems)
    days = _whole(u.due_in_days, "due period", problems)
    if due is None and days is not None:
        due = invoice.issue_date + timedelta(days=days)
    new_notes = u.description or None
    if due is None and new_notes is None:
        problems.append("What should change? This can update the due date or the notes.")
    if due is not None:
        if due < invoice.issue_date:
            problems.append("The due date is before the issue date.")
        notes.append(f"Due date: {invoice.due_date.isoformat()} → {due.isoformat()}.")
    if new_notes is not None:
        notes.append("Notes replaced.")
    line_inputs = [
        LineInput(li.description, li.quantity, li.unit_price, li.tax_rate) for li in lines
    ]
    return Draft(
        kind=DraftKind.INVOICE_UPDATE,
        title=f"Update {invoice.invoice_number}",
        values={
            "customer_id": str(invoice.customer_id),
            "invoice_number": invoice.invoice_number,
            "issue_date": invoice.issue_date.isoformat(),
            "due_date": (due or invoice.due_date).isoformat(),
            "currency": invoice.currency,
            "notes": new_notes if new_notes is not None else invoice.notes,
            "lines": _line_values(line_inputs),
            "version": invoice.version,
        },
        currency=invoice.currency,
        totals=Totals(invoice.subtotal, invoice.tax_total, invoice.total),
        target_id=invoice.id,
        notes=notes,
        problems=problems,
    )


def payment_draft(
    u: Understanding,
    invoices: Sequence[Invoice],
    customers: Sequence[Contact],
    accounts: Sequence[BankAccount],
    *,
    today: date,
) -> Draft:
    """A payment received on an invoice: named by number, or the customer's
    unpaid invoice (the one whose balance matches the amount, else the oldest)."""
    notes: list[str] = []
    problems: list[str] = []
    invoice = _paid_invoice(u, invoices, customers, notes, problems)
    if invoice is None:
        return Draft(DraftKind.PAYMENT, "Record a payment", {}, problems=problems)
    if invoice.status not in PAYABLE:
        state = invoice.status.value.replace("_", " ").lower()
        problems.append(
            f"{invoice.invoice_number} is {state}; payments are recorded on approved "
            "or sent invoices."
        )
    amount = _amount(u.amount, "amount", problems) if u.amount.strip() else None
    if amount is None and not u.amount.strip():
        amount = invoice.balance
        notes.append(f"The full balance of {invoice.balance} {invoice.currency}.")
    if amount is not None and amount > invoice.balance:
        problems.append(
            f"{amount} is more than the {invoice.balance} {invoice.currency} still due "
            f"on {invoice.invoice_number}."
        )
    when = _date(u.date, "date", problems) or today
    account = _account(u.bank_account, accounts, invoice.currency, notes, problems)
    who = invoice.customer_name or "the customer"
    return Draft(
        kind=DraftKind.PAYMENT,
        title=f"Payment from {who} for {invoice.invoice_number}",
        values={
            "amount": _plain(amount) if amount is not None else "",
            "account_id": str(account.id) if account else None,
            "payment_date": when.isoformat(),
            "reference": None,
            "version": invoice.version,
        },
        currency=invoice.currency,
        totals=Totals(amount, ZERO, amount) if amount is not None else None,
        target_id=invoice.id,
        notes=notes,
        problems=problems,
    )


def _paid_invoice(
    u: Understanding,
    invoices: Sequence[Invoice],
    customers: Sequence[Contact],
    notes: list[str],
    problems: list[str],
) -> Invoice | None:
    if u.invoice_number.strip():
        found = find_invoice(u.invoice_number, invoices)
        if found is None:
            problems.append(f"No invoice {u.invoice_number} was found.")
        return found
    name = u.customer_name.strip()
    if not name:
        problems.append("Which invoice was paid? Give its number or the customer's name.")
        return None
    match = match_contact(ContactKeys(name, None), customers)
    if match is None:
        problems.append(f"No customer named '{name}'.")
        return None
    unpaid = sorted(
        (i for i in invoices if i.customer_id == match.id and i.status in PAYABLE),
        key=lambda i: (i.due_date, i.invoice_number),
    )
    if not unpaid:
        problems.append(f"{match.name} has no invoices waiting for payment.")
        return None
    try:
        amount = parse_amount(u.amount) if u.amount.strip() else None
    except ValueError:
        amount = None
    exact = [i for i in unpaid if amount is not None and i.balance == amount]
    chosen = exact[0] if exact else unpaid[0]
    if len(unpaid) > 1:
        why = "its balance matches" if exact else "it is the oldest"
        others = ", ".join(i.invoice_number for i in unpaid if i.id != chosen.id)
        notes.append(
            f"{match.name} has {len(unpaid)} unpaid invoices; this goes to "
            f"{chosen.invoice_number} because {why}. Others: {others}. "
            "Name the invoice number to choose another."
        )
    return chosen
