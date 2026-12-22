"""Document intelligence rules without AI or Google: upload checks, the
extraction schema, backend validation, and record proposals."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.core.errors import DomainValidationError
from app.documents.extraction import (
    EXTRACTION_SCHEMA,
    FIELDS,
    MAX_LINES,
    DocumentType,
    ExtractedLine,
    Extraction,
)
from app.documents.files import JPEG, MAX_IMAGE_BYTES, PDF, PNG, check_upload, safe_file_name
from app.documents.proposal import ProposalKind, propose
from app.documents.review import Books, Severity, parse_amount, review
from app.models.contacts import ContactStatus, Customer, Vendor
from app.models.expenses import Expense
from app.models.invoices import Invoice

ORG = uuid.uuid4()
PDF_BYTES = b"%PDF-1.7\n% test\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\0" * 16


# --- Files ------------------------------------------------------------------------------


def test_type_is_decided_by_content_not_name():
    assert check_upload(PDF_BYTES, "scan.png", max_bytes=1000).mime_type == PDF
    assert check_upload(PNG_BYTES, "x", max_bytes=1000).mime_type == PNG
    assert check_upload(JPEG_BYTES, "x", max_bytes=1000).mime_type == JPEG
    with pytest.raises(DomainValidationError, match="PDF, JPEG or PNG"):
        check_upload(b"<html>", "invoice.pdf", max_bytes=1000)


def test_size_limits():
    with pytest.raises(DomainValidationError, match="empty"):
        check_upload(b"", "a.pdf", max_bytes=1000)
    with pytest.raises(DomainValidationError, match="larger than"):
        check_upload(PDF_BYTES + b"x" * 2000, "a.pdf", max_bytes=1000)
    big_photo = JPEG_BYTES + b"\0" * MAX_IMAGE_BYTES
    with pytest.raises(DomainValidationError, match="5 MB"):
        check_upload(big_photo, "a.jpg", max_bytes=50 * 1024 * 1024)


def test_fingerprint_is_sha256_of_content():
    a = check_upload(PDF_BYTES, "a.pdf", max_bytes=1000)
    b = check_upload(PDF_BYTES, "b.pdf", max_bytes=1000)
    assert a.sha256 == b.sha256 and len(a.sha256) == 64


@pytest.mark.parametrize(
    ("name", "mime", "expected"),
    [
        ("C:\\scans\\bill.PDF", PDF, "bill.PDF"),
        ("../../etc/passwd", PDF, "passwd.pdf"),
        ("photo.jpeg", JPEG, "photo.jpeg"),
        ("photo.png", JPEG, "photo.png.jpg"),  # the extension follows the content
        ("", PDF, "document.pdf"),
        (None, PNG, "document.png"),
        ("in\x00voice?.pdf", PDF, "in voice.pdf"),
    ],
)
def test_safe_file_names(name, mime, expected):
    assert safe_file_name(name, mime) == expected


def test_long_names_are_shortened_keeping_the_extension():
    name = safe_file_name("x" * 400 + ".pdf", PDF)
    assert len(name) <= 150 and name.endswith(".pdf")


# --- Extraction schema --------------------------------------------------------------------


def test_schema_requires_every_property_and_allows_no_others():
    assert EXTRACTION_SCHEMA["additionalProperties"] is False
    assert set(EXTRACTION_SCHEMA["required"]) == set(EXTRACTION_SCHEMA["properties"])
    assert set(Extraction.model_fields) - {"model"} == set(EXTRACTION_SCHEMA["properties"])
    assert set(FIELDS) <= set(EXTRACTION_SCHEMA["properties"])


def test_extraction_is_lenient_with_size_and_unknown_flags():
    x = Extraction.model_validate(
        {
            "document_type": "other",
            "summary": "s" * 2000,
            "line_items": [{"description": f"l{i}"} for i in range(MAX_LINES + 20)],
            "uncertain_fields": ["total", "made_up_field"],
        }
    )
    assert len(x.summary) == 500
    assert len(x.line_items) == MAX_LINES
    assert x.uncertain_fields == ["total"]


# --- Review -------------------------------------------------------------------------------


def receipt(**fields) -> Extraction:
    base = {
        "document_type": DocumentType.EXPENSE_RECEIPT,
        "summary": "Laptop stand from Desk Co",
        "vendor_name": "Desk Co Pvt. Ltd.",
        "document_number": "R-77",
        "issue_date": "2026-12-03",
        "currency": "INR",
        "subtotal": "1000.00",
        "tax_total": "180.00",
        "total": "1180.00",
        "line_items": [
            ExtractedLine(
                description="Stand", quantity="2", unit_price="500", tax_rate="18", amount="1180"
            )
        ],
        "expense_category": "Equipment and hardware",
    }
    return Extraction.model_validate(base | fields)


def vendor(name: str, **fields) -> Vendor:
    return Vendor(organization_id=ORG, name=name, **fields)


def books(**fields) -> Books:
    base = {
        "organization_name": "Acme Labs",
        "vendors": [],
        "customers": [],
        "invoices": [],
        "expenses": [],
    }
    return Books(**(base | fields))


def codes(r) -> set[str]:
    return {i.code for i in r.issues}


def test_consistent_receipt_from_known_vendor_has_no_issues():
    desk = vendor("Desk Co")
    r = review(receipt(), books(vendors=[desk]))
    assert r.issues == []
    assert r.vendor and r.vendor.id == desk.id and r.vendor.exact
    assert r.parsed.total == Decimal("1180.00") and r.parsed.issue_date == date(2026, 12, 3)


def test_totals_that_do_not_add_up_are_errors():
    r = review(receipt(total="1200.00"), books())
    assert "totals_mismatch" in codes(r)
    assert "lines_mismatch" in codes(r)
    assert r.has_errors


def test_unreadable_values_and_missing_fields():
    r = review(
        receipt(total="1,180.00", issue_date="03/12/2026", vendor_name="", currency="RUPEES"),
        books(),
    )
    assert {"unreadable_amount", "unreadable_date", "missing", "unknown_currency"} <= codes(r)
    missing = {i.field for i in r.issues if i.code == "missing"}
    assert "vendor_name" in missing


def test_parse_amount_refuses_ambiguous_formats():
    assert parse_amount(" 12.50 ") == Decimal("12.50")
    assert parse_amount("") is None
    for bad in ("1,234.50", "$12", "12.", "1e3"):
        with pytest.raises(ValueError):
            parse_amount(bad)


def test_vendor_identity_exact_similar_new_and_archived():
    assert "new_vendor" in codes(review(receipt(), books()))

    similar = review(
        receipt(vendor_name="Northwind Trader"), books(vendors=[vendor("Northwind Traders")])
    )
    assert similar.vendor and not similar.vendor.exact
    assert any(i.code == "similar_vendor" and i.severity == Severity.REVIEW for i in similar.issues)

    archived = vendor("Desk Co", status=ContactStatus.ARCHIVED)
    assert review(receipt(), books(vendors=[archived])).vendor is None

    by_tax_id = vendor("Totally Different", tax_id="29ABCDE1234F1Z5")
    r = review(receipt(vendor_tax_id="29abcde1234f1z5"), books(vendors=[by_tax_id]))
    assert r.vendor and r.vendor.id == by_tax_id.id and r.vendor.reasons == ["tax_id"]


def test_a_document_from_ourselves_is_probably_a_sales_invoice():
    r = review(receipt(vendor_name="Acme Labs Pvt Ltd"), books())
    assert "issued_by_you" in codes(r)


def test_duplicate_expense_by_reference_or_date_and_amount():
    desk = vendor("Desk Co")
    existing = Expense(
        organization_id=ORG,
        vendor_id=desk.id,
        expense_date=date(2026, 12, 3),
        category="Other",
        currency="INR",
        subtotal=Decimal("1000.00"),
        tax_total=Decimal("180.00"),
        total=Decimal("1180.00"),
        reference="r-77",
        line_set_id=uuid.uuid4(),
    )
    r = review(receipt(), books(vendors=[desk], expenses=[existing]))
    assert "possible_duplicate" in codes(r)
    assert r.duplicates[0].id == existing.id
    assert r.duplicates[0].reasons == ["same_reference", "same_date_and_amount"]


def test_sales_invoice_checks_customer_and_existing_number():
    acme = Customer(organization_id=ORG, name="Globex")
    inv = Invoice(
        organization_id=ORG,
        invoice_number="INV-0007",
        customer_id=acme.id,
        issue_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        currency="INR",
        subtotal=Decimal(100),
        tax_total=Decimal(0),
        total=Decimal(100),
        line_set_id=uuid.uuid4(),
    )
    x = receipt(
        document_type=DocumentType.SALES_INVOICE,
        customer_name="GLOBEX INC",
        document_number="inv-0007",
        vendor_name="Acme Labs",
    )
    r = review(x, books(customers=[acme], invoices=[inv]))
    assert r.customer and r.customer.exact
    assert r.duplicates[0].entity == "invoice"
    assert "issued_by_you" not in codes(r)  # only checked for bills and receipts


def test_payment_confirmation_finds_the_invoice_it_settles():
    customer = Customer(organization_id=ORG, name="Globex")
    inv = Invoice(
        organization_id=ORG,
        invoice_number="INV-0009",
        customer_id=customer.id,
        issue_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        currency="INR",
        subtotal=Decimal(500),
        tax_total=Decimal(0),
        total=Decimal(500),
        amount_paid=Decimal(100),
        line_set_id=uuid.uuid4(),
    )
    x = Extraction(
        document_type=DocumentType.PAYMENT_CONFIRMATION,
        amount_paid="450",
        payment_date="2026-12-10",
        paid_document_number="INV-0009",
        currency="INR",
    )
    r = review(x, books(invoices=[inv]))
    assert r.paid_invoice and r.paid_invoice.id == inv.id
    assert "overpayment" in codes(r)  # 450 > balance 400

    missing = review(x.model_copy(update={"paid_document_number": "INV-9999"}), books())
    assert "invoice_not_found" in codes(missing)


def test_uncertain_fields_become_review_flags():
    r = review(
        receipt(uncertain_fields=["issue_date", "total"]), books(vendors=[vendor("Desk Co")])
    )
    flags = [(i.field, i.severity) for i in r.issues]
    assert flags == [("issue_date", Severity.REVIEW), ("total", Severity.REVIEW)]


# --- Proposals ----------------------------------------------------------------------------


def test_receipt_proposes_a_paid_expense_with_its_lines():
    desk = vendor("Desk Co")
    x = receipt()
    p = propose(x, review(x, books(vendors=[desk])))
    assert p and p.kind == ProposalKind.EXPENSE
    v = p.values
    assert v["vendor_id"] == str(desk.id)
    assert v["payment_status"] == "PAID"
    assert v["category"] == "Equipment and hardware"
    assert v["reference"] == "R-77" and v["expense_date"] == "2026-12-03"
    assert v["lines"] == [
        {"description": "Stand", "quantity": "2", "unit_price": "500.0000", "tax_rate": "18"}
    ]


def test_without_lines_one_line_carries_the_totals():
    x = receipt(
        line_items=[],
        document_type=DocumentType.PURCHASE_INVOICE,
        expense_category="not a category",
    )
    p = propose(x, review(x, books()))
    assert p and p.values["payment_status"] == "UNPAID"
    assert p.values["category"] == "Other"
    assert p.values["vendor_id"] is None and p.values["vendor_name"] == "Desk Co Pvt. Ltd."
    (line,) = p.values["lines"]
    assert line["unit_price"] == "1000.0000" and line["tax_rate"] == "18"


def test_similar_vendor_is_not_filled_in():
    x = receipt(vendor_name="Northwind Trader")
    p = propose(x, review(x, books(vendors=[vendor("Northwind Traders")])))
    assert p and p.values["vendor_id"] is None


def test_sales_invoice_and_payment_proposals():
    globex = Customer(organization_id=ORG, name="Globex")
    x = receipt(
        document_type=DocumentType.SALES_INVOICE,
        customer_name="Globex",
        document_number="INV-0042",
        due_date="2027-01-02",
    )
    p = propose(x, review(x, books(customers=[globex])))
    assert p and p.kind == ProposalKind.INVOICE
    assert p.values["customer_id"] == str(globex.id)
    assert p.values["invoice_number"] == "INV-0042" and p.values["due_date"] == "2027-01-02"

    other = Extraction(document_type=DocumentType.OTHER)
    assert propose(other, review(other, books())) is None
