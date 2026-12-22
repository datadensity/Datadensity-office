"""Invoice PDFs (D-043): the pure content rules, the organisation's invoice
details, and the download end to end."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.finance.invoice_document import (
    amount_in_words,
    build_invoice_document,
    format_amount,
    indian_words,
)
from app.finance.invoice_profile import InvoiceProfile, state_of_gstin
from app.models.contacts import Customer
from app.models.invoices import Invoice, InvoiceStatus
from app.models.lines import InvoiceItem
from tests.support import API, setup_org

ORG = uuid.uuid4()
GSTIN = "29ABCDE1234F1Z5"


# --- Pure rules -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("amount", "currency", "text"),
    [
        ("3540.00", "INR", "3,540.00"),
        ("100000.00", "INR", "1,00,000.00"),
        ("12345678.50", "INR", "1,23,45,678.50"),
        ("999.00", "INR", "999.00"),
        ("12345678.50", "USD", "12,345,678.50"),
        ("1500", "JPY", "1,500"),
        ("-250.00", "INR", "-250.00"),
    ],
)
def test_amounts_are_grouped_by_currency(amount, currency, text):
    assert format_amount(Decimal(amount), currency) == text


def test_amounts_in_words_use_the_indian_scale():
    assert indian_words(3540) == "Three Thousand Five Hundred Forty"
    assert indian_words(12_34_567) == "Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven"
    assert indian_words(2_00_00_000) == "Two Crore"
    assert amount_in_words(Decimal("3540.50"), "INR") == (
        "Indian Rupees Three Thousand Five Hundred Forty and Fifty Paise Only"
    )
    assert amount_in_words(Decimal("100.00"), "INR") == "Indian Rupees One Hundred Only"
    assert amount_in_words(Decimal("100.00"), "USD") is None


def test_unit_prices_keep_only_meaningful_decimals():
    from app.finance.invoice_document import format_price

    assert format_price(Decimal("1500.0000"), "INR") == "1,500.00"
    assert format_price(Decimal("0.1250"), "INR") == "0.125"
    assert format_price(Decimal("1500.0000"), "JPY") == "1,500"


def test_gstin_gives_the_state():
    assert state_of_gstin(GSTIN) == "Karnataka (29)"
    assert state_of_gstin("27AAAAA0000A1Z5") == "Maharashtra (27)"
    assert state_of_gstin(None) is None


def test_invoice_profile_is_checked_and_normalised():
    p = InvoiceProfile(gstin=" 29abcde1234f1z5 ", ifsc="hdfc0001234", email="", terms="  ")
    assert (p.gstin, p.ifsc, p.email, p.terms) == (GSTIN, "HDFC0001234", None, None)
    assert p.state == "Karnataka (29)" and p.has_bank_details
    for bad in (
        {"gstin": "29ABCDE1234"},
        {"gstin": "99ABCDE1234F1Z5"},
        {"ifsc": "HDFC1234"},
        {"upi_id": "not-an-upi"},
        {"email": "nope"},
        {"unknown": "x"},
    ):
        with pytest.raises(ValidationError):
            InvoiceProfile(**bad)


def _invoice(**fields) -> Invoice:
    fields = {"invoice_number": "INV-00007"} | fields
    return Invoice(
        organization_id=ORG,
        customer_id=uuid.uuid4(),
        issue_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        currency="INR",
        subtotal=Decimal("3000.00"),
        tax_total=Decimal("540.00"),
        total=Decimal("3540.00"),
        line_set_id=uuid.uuid4(),
        **fields,
    )


def _line(position: int, description: str) -> InvoiceItem:
    return InvoiceItem(
        organization_id=ORG,
        invoice_id=uuid.uuid4(),
        line_set_id=uuid.uuid4(),
        position=position,
        description=description,
        quantity=Decimal("2.0000"),
        unit_price=Decimal("1500.0000"),
        tax_rate=Decimal("18.00"),
        line_subtotal=Decimal("3000.00"),
        line_tax=Decimal("540.00"),
        line_total=Decimal("3540.00"),
    )


def test_document_content_for_a_gst_invoice():
    customer = Customer(
        organization_id=ORG,
        name="Acme Pvt Ltd",
        billing_address="12 MG Road\nPune",
        tax_id="27AAAAA0000A1Z5",
    )
    doc = build_invoice_document(
        organization_name="testing",
        profile=InvoiceProfile(
            legal_name="Testing Labs Pvt Ltd",
            address="1 Residency Rd\nBengaluru",
            gstin=GSTIN,
            ifsc="HDFC0001234",
            upi_id="testing@hdfc",
            terms="Pay within 30 days.",
        ),
        invoice=_invoice(amount_paid=Decimal("1000.00")),
        status=InvoiceStatus.PARTIALLY_PAID,
        customer=customer,
        lines=[_line(2, "Second"), _line(1, "First")],
    )
    assert doc.title == "TAX INVOICE" and doc.watermark is None
    assert doc.seller_name == "Testing Labs Pvt Ltd"
    assert "GSTIN 29ABCDE1234F1Z5" in doc.seller_lines
    assert doc.buyer_lines == ["12 MG Road", "Pune", "GSTIN 27AAAAA0000A1Z5"]
    # Place of supply is the buyer's state, from their GSTIN.
    assert ("Place of supply", "Maharashtra (27)") in doc.facts
    assert [x.description for x in doc.lines] == ["First", "Second"]
    assert doc.lines[0].unit_price == "1,500.00"
    assert (doc.lines[0].quantity, doc.lines[0].taxable, doc.lines[0].amount) == (
        "2",
        "3,000.00",
        "3,540.00",
    )
    assert doc.totals[-1] == ("Balance due", "INR 2,540.00")
    assert doc.payment_lines == ["IFSC: HDFC0001234", "UPI: testing@hdfc"]
    assert doc.amount_in_words == "Indian Rupees Three Thousand Five Hundred Forty Only"


def test_document_without_details_is_a_plain_invoice_and_drafts_are_marked():
    doc = build_invoice_document(
        organization_name="testing",
        profile=InvoiceProfile(),
        invoice=_invoice(invoice_number="2026/12-001"),
        status=InvoiceStatus.DRAFT,
        customer=None,
        lines=[],
    )
    assert (doc.title, doc.seller_name, doc.watermark) == ("INVOICE", "testing", "DRAFT")
    assert doc.file_name == "2026_12-001.pdf"
    assert not any(label == "Place of supply" for label, _ in doc.facts)


# --- API --------------------------------------------------------------------------------


LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}


@pytest.fixture
def base(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return f"{API}/organizations/{org['id']}"


def test_invoice_details_are_saved_and_the_pdf_downloads(client, base):
    org = client.get(base).json()
    assert org["invoice_profile"] == {
        k: None
        for k in (
            "legal_name",
            "address",
            "gstin",
            "email",
            "phone",
            "bank_name",
            "account_name",
            "account_number",
            "ifsc",
            "upi_id",
            "terms",
        )
    }
    bad = client.patch(base, json={"invoice_profile": {"gstin": "nope"}, "version": org["version"]})
    assert bad.status_code == 422

    saved = client.patch(
        base,
        json={
            "invoice_profile": {"legal_name": "Testing Labs", "gstin": GSTIN},
            "version": org["version"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["invoice_profile"]["gstin"] == GSTIN

    customer = client.post(f"{base}/customers", json={"name": "Acme"}).json()
    invoice = client.post(
        f"{base}/invoices",
        json={"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [LINE]},
    ).json()

    res = client.get(f"{base}/invoices/{invoice['id']}/pdf")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"] == 'attachment; filename="INV-00001.pdf"'
    assert res.content.startswith(b"%PDF-") and len(res.content) > 1000

    assert client.get(f"{base}/invoices/{uuid.uuid4()}/pdf").status_code == 404
