"""Pure finance rules: currencies, money, matching, numbering, lifecycle."""

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from app.core.errors import DomainValidationError, PermissionDeniedError
from app.finance.currency import is_currency, minor_units
from app.finance.lifecycle import (
    INVOICE_TRANSITIONS,
    ApprovalRequired,
    InvalidTransition,
    InvoiceAction,
    display_status,
    status_after_payment,
    transition,
)
from app.finance.matching import (
    ContactKeys,
    MatchReason,
    match_reasons,
    normalise_name,
    normalise_tax_id,
)
from app.finance.money import LineInput, calculate, line_amounts, quantize
from app.finance.numbering import next_invoice_number
from app.models.invoices import Invoice, InvoiceStatus


def test_currencies_and_minor_units():
    assert is_currency("INR") and is_currency("USD") and not is_currency("XYZ")
    assert minor_units("USD") == 2
    assert minor_units("JPY") == 0
    assert minor_units("KWD") == 3
    with pytest.raises(DomainValidationError):
        minor_units("XYZ")


@pytest.mark.parametrize(
    ("amount", "currency", "expected"),
    [
        ("10.005", "USD", "10.01"),  # half-up, not banker's rounding
        ("10.015", "USD", "10.02"),
        ("-10.005", "USD", "-10.01"),
        ("99.5", "JPY", "100"),
        ("1.2345", "KWD", "1.235"),
        ("7", "INR", "7.00"),
    ],
)
def test_quantize_rounds_half_up_to_minor_units(amount, currency, expected):
    assert str(quantize(D(amount), currency)) == expected


def test_line_amounts_round_each_line():
    line = LineInput("Design", quantity=D("3"), unit_price=D("33.333"), tax_rate=D("18"))
    a = line_amounts(line, "INR")
    assert (a.subtotal, a.tax, a.total) == (D("100.00"), D("18.00"), D("118.00"))


def test_document_totals_are_sums_of_rounded_lines():
    lines = [
        LineInput("A", D("1"), D("0.125"), D("10")),  # 0.13 + 0.01
        LineInput("B", D("1"), D("0.125"), D("10")),  # 0.13 + 0.01
    ]
    amounts, totals = calculate(lines, "USD")
    assert totals.subtotal == sum(a.subtotal for a in amounts) == D("0.26")
    assert totals.tax_total == D("0.02")
    assert totals.total == D("0.28")


def test_discount_lines_allowed_but_total_not_negative():
    _, totals = calculate(
        [LineInput("Work", D("1"), D("100")), LineInput("Discount", D("1"), D("-20"))], "USD"
    )
    assert totals.total == D("80.00")
    with pytest.raises(DomainValidationError, match="negative"):
        calculate([LineInput("Refund", D("1"), D("-5"))], "USD")


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        ([], "at least one line"),
        ([LineInput(" ", D("1"), D("1"))], "description"),
        ([LineInput("x", D("0"), D("1"))], "quantity"),
        ([LineInput("x", D("1"), D("1"), D("101"))], "tax rate"),
    ],
)
def test_invalid_lines_are_rejected(lines, message):
    with pytest.raises(DomainValidationError, match=message):
        calculate(lines, "USD")


def test_name_normalisation_ignores_case_punctuation_and_legal_suffixes():
    assert normalise_name("Acme Pvt. Ltd.") == normalise_name("ACME") == "acme"
    assert normalise_name("Smith & Sons, Inc.") == "smith and sons"
    assert normalise_name("Café Noir GmbH") == "cafe noir"
    assert normalise_name("Ltd") == "ltd"  # never normalised to nothing
    assert normalise_tax_id(" 27-aaa pl1234 c ") == "27AAAPL1234C"


def test_match_reasons_strongest_first():
    probe = ContactKeys("Acme Ltd", email="Billing@Acme.com", tax_id="GST-1")
    same = ContactKeys("ACME", email="billing@acme.com", tax_id="gst1")
    assert match_reasons(probe, same) == [MatchReason.TAX_ID, MatchReason.EMAIL, MatchReason.NAME]
    assert match_reasons(probe, ContactKeys("Other")) == []
    # Missing values never match each other.
    assert match_reasons(ContactKeys("A"), ContactKeys("B")) == []


def test_invoice_numbers_continue_the_sequence():
    assert next_invoice_number([]) == "INV-00001"
    assert next_invoice_number(["INV-00007", "inv-00003", "2026/99", "INV-X"]) == "INV-00008"


def _invoice(status: InvoiceStatus, due: date) -> Invoice:
    return Invoice(
        organization_id=uuid.uuid4(),
        invoice_number="INV-1",
        customer_id=uuid.uuid4(),
        issue_date=date(2026, 1, 1),
        due_date=due,
        currency="USD",
        subtotal=D(100),
        tax_total=D(0),
        total=D(100),
        line_set_id=uuid.uuid4(),
        status=status,
    )


def test_transitions_follow_the_rules():
    S = InvoiceStatus
    rules = INVOICE_TRANSITIONS
    # Submitting and approving belong to the approval workflow (D-027).
    with pytest.raises(ApprovalRequired):
        transition(rules, InvoiceAction.SUBMIT, S.DRAFT, is_manager=True)
    assert (
        transition(rules, InvoiceAction.SUBMIT, S.DRAFT, is_manager=False, via_workflow=True)
        == S.PENDING_APPROVAL
    )
    with pytest.raises(PermissionDeniedError):
        transition(rules, InvoiceAction.APPROVE, S.DRAFT, is_manager=False, via_workflow=True)
    with pytest.raises(InvalidTransition):  # a draft is submitted first
        transition(rules, InvoiceAction.APPROVE, S.DRAFT, is_manager=True, via_workflow=True)
    assert (
        transition(
            rules, InvoiceAction.APPROVE, S.PENDING_APPROVAL, is_manager=True, via_workflow=True
        )
        == S.APPROVED
    )
    with pytest.raises(InvalidTransition):
        transition(rules, InvoiceAction.MARK_SENT, S.DRAFT, is_manager=True)
    with pytest.raises(InvalidTransition):
        transition(rules, InvoiceAction.CANCEL, S.PAID, is_manager=True)


def test_overdue_is_derived_never_stored():
    today = date(2026, 12, 17)
    assert display_status(_invoice(InvoiceStatus.SENT, date(2026, 12, 16)), today) == "OVERDUE"
    assert display_status(_invoice(InvoiceStatus.SENT, today), today) == "SENT"
    assert display_status(_invoice(InvoiceStatus.DRAFT, date(2020, 1, 1)), today) == "DRAFT"
    assert status_after_payment(D(100), D(40)) == InvoiceStatus.PARTIALLY_PAID
    assert status_after_payment(D(100), D(100)) == InvoiceStatus.PAID
