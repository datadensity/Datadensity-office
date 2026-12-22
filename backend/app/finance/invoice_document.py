"""The content of an invoice PDF, as plain text (D-043).

Pure: everything printed is decided here (labels, formatted amounts, the amount
in words, the place of supply) and tested without drawing anything. The
renderer (`services/finance/invoice_pdf.py`) only lays it out.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.finance.invoice_profile import InvoiceProfile, state_of_gstin
from app.finance.money import quantize
from app.models.contacts import Customer
from app.models.invoices import Invoice, InvoiceStatus
from app.models.lines import InvoiceItem

# Shown across the page: the document is not (or no longer) a valid invoice.
WATERMARKS = {
    InvoiceStatus.DRAFT: "DRAFT",
    InvoiceStatus.PENDING_APPROVAL: "DRAFT",
    InvoiceStatus.CANCELLED: "CANCELLED",
}


@dataclass(frozen=True)
class DocumentLine:
    position: str
    description: str
    quantity: str
    unit_price: str
    taxable: str  # quantity × rate, before tax
    tax_rate: str
    tax: str
    amount: str  # with tax


@dataclass(frozen=True)
class InvoiceDocument:
    title: str  # "TAX INVOICE" when the seller has a GSTIN, else "INVOICE"
    number: str
    file_name: str
    watermark: str | None
    seller_name: str
    seller_lines: list[str]  # address lines, GSTIN, contact
    buyer_name: str
    buyer_lines: list[str]
    facts: list[tuple[str, str]]  # (label, value): dates, place of supply, currency
    lines: list[DocumentLine]
    totals: list[tuple[str, str]]  # (label, value); the last one is emphasised
    amount_in_words: str | None
    notes: str | None
    payment_lines: list[str] = field(default_factory=list)
    terms: str | None = None


def format_amount(amount: Decimal, currency: str) -> str:
    """Grouped digits, keeping the stored decimals: 1,00,000.00 for INR (lakh
    grouping), 100,000.00 otherwise."""
    sign = "-" if amount < 0 else ""
    text = format(abs(amount), "f")
    whole, _, fraction = text.partition(".")
    if currency == "INR" and len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        whole = ",".join([*groups, tail])
    else:
        whole = f"{int(whole):,}"
    return f"{sign}{whole}.{fraction}" if fraction else f"{sign}{whole}"


def format_price(price: Decimal, currency: str) -> str:
    """Unit prices keep up to 4 decimals; shown at the currency's precision
    unless the extra digits matter (1,500.00, but 0.1250)."""
    short = quantize(price, currency)
    return format_amount(short if short == price else price.normalize(), currency)


def format_quantity(quantity: Decimal) -> str:
    """2 rather than 2.0000; 1.5 stays 1.5."""
    text = format(quantity.normalize(), "f")
    return text


def format_rate(rate: Decimal) -> str:
    return f"{format_quantity(rate)}%"


def format_date(value: date) -> str:
    return value.strftime("%d %b %Y")  # 01 Dec 2026: unambiguous in every locale


_ONES = (
    "Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen "
    "Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen"
).split()
_TENS = "_ _ Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()


def _below_hundred(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + (f" {_ONES[ones]}" if ones else "")


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rest:
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def indian_words(n: int) -> str:
    """Whole number in words with the Indian scale: crore, lakh, thousand."""
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    if crore:
        parts.append(f"{indian_words(crore)} Crore")
    lakh, n = divmod(n, 100_000)
    if lakh:
        parts.append(f"{_below_hundred(lakh)} Lakh")
    thousand, n = divmod(n, 1000)
    if thousand:
        parts.append(f"{_below_hundred(thousand)} Thousand")
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def amount_in_words(amount: Decimal, currency: str) -> str | None:
    """'Indian Rupees Three Thousand Five Hundred Forty Only'. INR only: other
    currencies are printed in figures."""
    if currency != "INR" or amount < 0:
        return None
    rupees = int(amount)
    paise = int((amount - rupees) * 100)
    text = f"Indian Rupees {indian_words(rupees)}"
    if paise:
        text += f" and {indian_words(paise)} Paise"
    return f"{text} Only"


def _split(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def build_invoice_document(
    *,
    organization_name: str,
    profile: InvoiceProfile,
    invoice: Invoice,
    status: InvoiceStatus,
    customer: Customer | None,
    lines: list[InvoiceItem],
) -> InvoiceDocument:
    cur = invoice.currency

    seller_lines = _split(profile.address)
    if profile.gstin:
        seller_lines.append(f"GSTIN {profile.gstin}")
        if profile.state:
            seller_lines.append(f"State {profile.state}")
    contact = " · ".join(x for x in (profile.email, profile.phone) if x)
    if contact:
        seller_lines.append(contact)

    buyer_lines = _split(customer.billing_address if customer else None)
    if customer and customer.tax_id:
        buyer_lines.append(f"GSTIN {customer.tax_id}")
    if customer and customer.email:
        buyer_lines.append(customer.email)

    facts = [
        ("Invoice date", format_date(invoice.issue_date)),
        ("Due date", format_date(invoice.due_date)),
    ]
    place = state_of_gstin(customer.tax_id if customer else None) or profile.state
    if place:
        facts.append(("Place of supply", place))
    facts.append(("Currency", cur))

    doc_lines = [
        DocumentLine(
            position=str(i),
            description=line.description,
            quantity=format_quantity(line.quantity),
            unit_price=format_price(line.unit_price, cur),
            taxable=format_amount(line.line_subtotal, cur),
            tax_rate=format_rate(line.tax_rate),
            tax=format_amount(line.line_tax, cur),
            amount=format_amount(line.line_total, cur),
        )
        for i, line in enumerate(sorted(lines, key=lambda x: x.position), start=1)
    ]

    totals = [
        ("Taxable value", format_amount(invoice.subtotal, cur)),
        ("Tax", format_amount(invoice.tax_total, cur)),
        ("Total", f"{cur} {format_amount(invoice.total, cur)}"),
    ]
    if invoice.amount_paid:
        totals += [
            ("Paid", format_amount(invoice.amount_paid, cur)),
            ("Balance due", f"{cur} {format_amount(invoice.balance, cur)}"),
        ]

    payment_lines = []
    if profile.bank_name:
        payment_lines.append(f"Bank: {profile.bank_name}")
    if profile.account_name:
        payment_lines.append(f"Account name: {profile.account_name}")
    if profile.account_number:
        payment_lines.append(f"Account number: {profile.account_number}")
    if profile.ifsc:
        payment_lines.append(f"IFSC: {profile.ifsc}")
    if profile.upi_id:
        payment_lines.append(f"UPI: {profile.upi_id}")

    return InvoiceDocument(
        title="TAX INVOICE" if profile.gstin else "INVOICE",
        number=invoice.invoice_number,
        file_name=f"{re.sub(r'[^A-Za-z0-9._-]+', '_', invoice.invoice_number)}.pdf",
        watermark=WATERMARKS.get(status),
        seller_name=profile.legal_name or organization_name,
        seller_lines=seller_lines,
        buyer_name=customer.name if customer else "—",
        buyer_lines=buyer_lines,
        facts=facts,
        lines=doc_lines,
        totals=totals,
        amount_in_words=amount_in_words(invoice.total, cur),
        notes=invoice.notes,
        payment_lines=payment_lines,
        terms=profile.terms,
    )
