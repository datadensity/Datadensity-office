"""Copilot rules without AI or Google: the understanding schema, drafts built
from an instruction, and questions answered from the books."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.copilot.drafts import (
    DraftKind,
    contact_draft,
    expense_draft,
    find_invoice,
    invoice_draft,
    invoice_update_draft,
)
from app.copilot.queries import Books, findings, run_query
from app.copilot.understanding import UNDERSTANDING_SCHEMA, Intent, Item, Topic, Understanding
from app.models.contacts import ContactStatus, Customer, Vendor
from app.models.expenses import Expense, ExpenseStatus, PaymentStatus
from app.models.invoices import Invoice, InvoiceStatus
from app.models.lines import InvoiceItem

ORG = uuid.uuid4()
TODAY = date(2026, 12, 17)


def customer(name: str, **kw) -> Customer:
    return Customer(organization_id=ORG, name=name, **kw)


def vendor(name: str, **kw) -> Vendor:
    return Vendor(organization_id=ORG, name=name, **kw)


def invoice(number: str, customer_id, total: str, **kw) -> Invoice:
    values = {
        "organization_id": ORG,
        "invoice_number": number,
        "customer_id": customer_id,
        "issue_date": TODAY - timedelta(days=30),
        "due_date": TODAY - timedelta(days=15),
        "currency": "INR",
        "subtotal": Decimal(total),
        "tax_total": Decimal(0),
        "total": Decimal(total),
        "line_set_id": uuid.uuid4(),
        "status": InvoiceStatus.SENT,
    }
    return Invoice(**(values | kw))


def expense(total: str, **kw) -> Expense:
    values = {
        "organization_id": ORG,
        "expense_date": TODAY,
        "category": "Software and subscriptions",
        "currency": "INR",
        "subtotal": Decimal(total),
        "tax_total": Decimal(0),
        "total": Decimal(total),
        "line_set_id": uuid.uuid4(),
        "status": ExpenseStatus.APPROVED,
    }
    return Expense(**(values | kw))


def understood(intent: Intent, **kw) -> Understanding:
    return Understanding(intent=intent, **kw)


ABC = customer("ABC Technologies Pvt Ltd", payment_terms_days=30, currency="INR")


# --- Schema -------------------------------------------------------------------------------


def test_schema_requires_every_property_and_matches_the_model():
    props = UNDERSTANDING_SCHEMA["properties"]
    assert set(UNDERSTANDING_SCHEMA["required"]) == set(props)
    assert set(props) == set(Understanding.model_fields)
    assert props["intent"]["enum"] == [i.value for i in Intent]
    assert props["topic"]["enum"] == [t.value for t in Topic]
    item = props["items"]["items"]
    assert set(item["required"]) == set(Item.model_fields) and not item["additionalProperties"]


def test_values_are_clipped_and_items_capped():
    u = Understanding.model_validate(
        {"intent": "create_invoice", "description": "x" * 900, "items": [{}] * 80}
    )
    assert len(u.description) == 500 and len(u.items) == 50


# --- Invoice drafts -------------------------------------------------------------------------


def test_plan_example_resolves_the_customer_and_computes_the_due_date():
    """'Create an invoice for ABC Technologies for ₹25,000 for software
    development services, due in 15 days.' (plan §6.3)"""
    u = understood(
        Intent.CREATE_INVOICE,
        customer_name="ABC Technologies",
        amount="25000",
        currency="INR",
        description="Software development services",
        due_in_days="15",
    )
    d = invoice_draft(u, [ABC], today=TODAY, base_currency="INR", default_terms_days=30)
    assert d.ready and d.kind == DraftKind.INVOICE and d.new_contact is None
    assert d.values["customer_id"] == str(ABC.id)
    assert d.values["issue_date"] == "2026-12-17" and d.values["due_date"] == "2027-01-01"
    assert d.values["lines"] == [
        {
            "description": "Software development services",
            "quantity": "1",
            "unit_price": "25000",
            "tax_rate": "0",
        }
    ]
    assert d.totals and d.totals.total == Decimal("25000.00")


def test_unknown_customer_becomes_a_new_contact_to_create_first():
    u = understood(Intent.CREATE_INVOICE, customer_name="Globex", amount="100")
    d = invoice_draft(u, [ABC], today=TODAY, base_currency="USD", default_terms_days=30)
    assert d.ready and d.values["customer_id"] is None
    assert d.new_contact and (d.new_contact.kind, d.new_contact.name) == ("customers", "Globex")
    assert d.values["currency"] == "USD"  # nothing stated, no customer default: base


def test_similar_name_uses_the_existing_customer_with_a_note():
    u = understood(Intent.CREATE_INVOICE, customer_name="ABC Technologie", amount="10")
    d = invoice_draft(u, [ABC], today=TODAY, base_currency="INR", default_terms_days=30)
    assert d.values["customer_id"] == str(ABC.id)
    assert any("similar name" in n for n in d.notes)


def test_archived_customers_are_not_matched():
    gone = customer("Initech", status=ContactStatus.ARCHIVED)
    u = understood(Intent.CREATE_INVOICE, customer_name="Initech", amount="10")
    d = invoice_draft(u, [gone], today=TODAY, base_currency="INR", default_terms_days=30)
    assert d.new_contact is not None


def test_without_a_due_date_the_customers_terms_apply_later():
    u = understood(Intent.CREATE_INVOICE, customer_name="ABC Technologies", amount="10")
    d = invoice_draft(u, [ABC], today=TODAY, base_currency="INR", default_terms_days=14)
    assert d.values["due_date"] is None  # the invoice service applies the terms
    assert any("30 days" in n for n in d.notes)


def test_tax_inclusive_amount_is_split_and_listed_items_are_kept():
    u = understood(
        Intent.CREATE_INVOICE,
        customer_name="ABC Technologies",
        amount="11800",
        amount_includes_tax="yes",
        tax_rate="18",
    )
    d = invoice_draft(u, [ABC], today=TODAY, base_currency="INR", default_terms_days=30)
    assert d.values["lines"][0]["unit_price"] == "10000"
    assert d.totals and d.totals.total == Decimal("11800.00")

    items = [Item(description="Design", quantity="2", unit_price="500", tax_rate="18")]
    u = understood(Intent.CREATE_INVOICE, customer_name="ABC Technologies", items=items)
    d = invoice_draft(u, [ABC], today=TODAY, base_currency="INR", default_terms_days=30)
    assert d.totals and (d.totals.subtotal, d.totals.total) == (
        Decimal("1000.00"),
        Decimal("1180.00"),
    )


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"amount": "100"}, "Which customer"),
        ({"customer_name": "ABC Technologies"}, "How much"),
        ({"customer_name": "ABC Technologies", "amount": "lots"}, "as a number"),
        ({"customer_name": "ABC Technologies", "amount": "5", "currency": "XYZ"}, "currency"),
        ({"customer_name": "ABC Technologies", "amount": "5", "due_date": "2026-01-01"}, "before"),
        ({"customer_name": "ABC Technologies", "amount": "-5"}, ""),
        ({"customer_name": "ABC Technologies", "amount": "5", "due_in_days": "soon"}, "days"),
    ],
)
def test_invoice_problems_block_confirmation(fields, problem):
    d = invoice_draft(
        understood(Intent.CREATE_INVOICE, **fields),
        [ABC],
        today=TODAY,
        base_currency="INR",
        default_terms_days=30,
    )
    assert not d.ready
    assert any(problem in p for p in d.problems)


# --- Expense and contact drafts -----------------------------------------------------------


def test_expense_draft_with_known_vendor_and_category():
    aws = vendor("Amazon Web Services", currency="USD")
    u = understood(
        Intent.RECORD_EXPENSE,
        vendor_name="Amazon Web Services",
        amount="240.50",
        expense_category="Software and subscriptions",
        payment_status="PAID",
        date="2026-12-10",
    )
    d = expense_draft(u, [aws], today=TODAY, base_currency="INR")
    assert d.ready and d.values["vendor_id"] == str(aws.id)
    assert d.values["currency"] == "USD"  # the vendor's default
    assert d.values["payment_status"] == "PAID" and d.values["expense_date"] == "2026-12-10"
    assert d.values["category"] == "Software and subscriptions"


def test_expense_without_vendor_or_known_category():
    u = understood(Intent.RECORD_EXPENSE, amount="300", expense_category="Snacks")
    d = expense_draft(u, [], today=TODAY, base_currency="INR")
    assert d.ready and d.values["vendor_id"] is None and d.new_contact is None
    assert d.values["category"] == "Other" and d.values["payment_status"] == "UNPAID"


def test_new_vendor_draft_and_refusing_duplicates():
    u = understood(
        Intent.CREATE_VENDOR,
        vendor_name="Seatwell",
        contact_email="bills@seatwell.test",
        payment_terms_days="45",
    )
    d = contact_draft(u, "vendors", [])
    assert d.ready and d.kind == DraftKind.VENDOR
    assert d.values["email"] == "bills@seatwell.test" and d.values["payment_terms_days"] == 45

    taken = contact_draft(u, "vendors", [vendor("Seatwell Pvt Ltd")])
    assert not taken.ready and "already" in taken.problems[0]
    bad = contact_draft(understood(Intent.CREATE_VENDOR, contact_email="nope"), "vendors", [])
    assert len(bad.problems) == 2  # no name, bad email


# --- Invoice updates ------------------------------------------------------------------------


def _line(invoice_id) -> InvoiceItem:
    return InvoiceItem(
        organization_id=ORG,
        invoice_id=invoice_id,
        line_set_id=uuid.uuid4(),
        position=1,
        description="Work",
        quantity=Decimal(1),
        unit_price=Decimal(100),
        tax_rate=Decimal(0),
        line_subtotal=Decimal(100),
        line_tax=Decimal(0),
        line_total=Decimal(100),
    )


def test_update_changes_only_the_due_date_of_a_draft():
    draft = invoice("INV-00007", ABC.id, "100", status=InvoiceStatus.DRAFT, notes="Keep", version=3)
    assert find_invoice("inv-00007", [draft]) is draft
    u = understood(Intent.UPDATE_INVOICE, invoice_number="INV-00007", due_date="2027-01-31")
    d = invoice_update_draft(u, draft, [_line(draft.id)])
    assert d.ready and d.target_id == draft.id
    assert d.values["due_date"] == "2027-01-31" and d.values["notes"] == "Keep"
    assert d.values["version"] == 3 and d.values["lines"][0]["unit_price"] == "100"


def test_update_refuses_sent_invoices_missing_numbers_and_no_change():
    sent = invoice("INV-00008", ABC.id, "100")
    u = understood(Intent.UPDATE_INVOICE, invoice_number="INV-00008", due_date="2027-01-31")
    assert "only drafts" in invoice_update_draft(u, sent, []).problems[0]
    assert "No invoice" in invoice_update_draft(u, None, []).problems[0]
    draft = invoice("INV-00009", ABC.id, "100", status=InvoiceStatus.DRAFT)
    nothing = understood(Intent.UPDATE_INVOICE, invoice_number="INV-00009")
    assert "What should change" in invoice_update_draft(nothing, draft, []).problems[0]


# --- Questions ------------------------------------------------------------------------------


@pytest.fixture
def books() -> Books:
    globex = customer("Globex")
    aws = vendor("AWS")
    return Books(
        customers=[ABC, globex],
        vendors=[aws],
        invoices=[
            invoice("INV-1", ABC.id, "1000", amount_paid=Decimal(400)),  # overdue, partly paid
            invoice("INV-2", ABC.id, "500", due_date=TODAY + timedelta(days=5)),  # not yet due
            invoice("INV-3", globex.id, "200", currency="USD"),  # overdue, other currency
            invoice("INV-4", globex.id, "900", status=InvoiceStatus.DRAFT),
            invoice("INV-5", globex.id, "300", status=InvoiceStatus.PAID, issue_date=TODAY),
            invoice("INV-6", ABC.id, "700", status=InvoiceStatus.CANCELLED),
        ],
        expenses=[
            expense("120", vendor_id=aws.id),
            expense("80", vendor_id=aws.id, payment_status=PaymentStatus.PAID),
            expense("50", expense_date=TODAY - timedelta(days=40)),  # last month, no vendor
            expense("999", status=ExpenseStatus.CANCELLED),
        ],
    )


def ask(topic: Topic, books: Books, **kw):
    result = run_query(understood(Intent.QUESTION, topic=topic, **kw), books, TODAY)
    assert result is not None
    return result


def amounts(result) -> dict[tuple[str, str], Decimal]:
    return {(f.label, f.currency): f.amount for f in result.figures}


def test_overdue_invoices_are_per_currency_balances(books):
    r = ask(Topic.OVERDUE_INVOICES, books)
    assert [row.cells["number"] for row in r.rows] == ["INV-1", "INV-3"]
    assert amounts(r) == {("Overdue", "INR"): Decimal(600), ("Overdue", "USD"): Decimal(200)}
    assert r.rows[0].href and r.rows[0].href.startswith("/invoices/")


def test_outstanding_and_customer_balances(books):
    r = ask(Topic.OUTSTANDING_INVOICES, books)
    assert {row.cells["number"] for row in r.rows} == {"INV-1", "INV-2", "INV-3"}
    r = ask(Topic.OUTSTANDING_INVOICES, books, customer_name="abc technologies")
    assert {row.cells["number"] for row in r.rows} == {"INV-1", "INV-2"}
    balances = ask(Topic.CUSTOMER_BALANCES, books)
    abc = next(row for row in balances.rows if row.cells["customer"] == ABC.name)
    assert (abc.cells["balance"], abc.cells["overdue"]) == ("1100", "600")


def test_unknown_customer_filters_to_nothing_with_a_note(books):
    r = ask(Topic.OUTSTANDING_INVOICES, books, customer_name="Nobody Inc")
    assert r.count == 0 and "No customer named" in r.notes[0]


def test_owed_to_vendors_counts_unpaid_live_expenses(books):
    r = ask(Topic.OWED_TO_VENDORS, books)
    assert amounts(r) == {("Owed", "INR"): Decimal(170)}
    assert [row.cells["vendor"] for row in r.rows] == ["AWS", "No vendor"]


def test_expenses_default_to_this_month_and_accept_a_period(books):
    r = ask(Topic.EXPENSES, books)
    assert r.period == (date(2026, 12, 1), TODAY)
    assert amounts(r) == {("Spent", "INR"): Decimal(200)}
    r = ask(Topic.EXPENSES, books, date_from="2026-11-01", date_to="2026-11-30")
    assert amounts(r) == {("Spent", "INR"): Decimal(50)}


def test_revenue_counts_approved_and_later_in_the_period(books):
    r = ask(Topic.REVENUE, books)
    assert [row.cells["number"] for row in r.rows] == ["INV-5"]
    r = ask(Topic.REVENUE, books, date_from="2026-01-01")
    assert amounts(r)[("Invoiced", "INR")] == Decimal(1800)  # INV-1, 2, 5; not draft/cancelled


def test_invoice_lookup_by_number_and_status(books):
    assert ask(Topic.INVOICES, books, invoice_number="inv-4").rows[0].cells["status"] == "DRAFT"
    overdue = ask(Topic.INVOICES, books, invoice_status="OVERDUE")
    assert {row.cells["number"] for row in overdue.rows} == {"INV-1", "INV-3"}


def test_overview_and_findings_text(books):
    r = ask(Topic.OVERVIEW, books)
    figures = amounts(r)
    assert figures[("To receive", "INR")] == Decimal(1100)
    assert figures[("Owed to vendors", "INR")] == Decimal(170)
    text = findings(ask(Topic.OVERDUE_INVOICES, books))
    assert "Overdue (INR): 600" in text and "number=INV-1" in text
    assert run_query(understood(Intent.QUESTION), books, TODAY) is None
