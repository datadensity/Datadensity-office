"""Approval workflow rules, without storage: state machine, policy, fingerprints, checks."""

import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.approvals.checks import (
    Confidence,
    expense_checks,
    expense_missing,
    invoice_checks,
    invoice_missing,
    source_review,
)
from app.approvals.policy import ApprovalPolicy, Approver, Approvers, may_approve, why_not_decide
from app.approvals.snapshot import MAX_PAYLOAD_CHARS, expense_snapshot, invoice_snapshot
from app.approvals.workflow import (
    FINAL,
    LIVE,
    OPEN,
    TRANSITIONS,
    InvalidApprovalStep,
    advance,
    step,
)
from app.db.models import Role
from app.documents.extraction import DocumentType, Extraction
from app.models.approvals import ApprovalRequest, ApprovalStatus, Operation
from app.models.base import utc_now
from app.models.contacts import ContactStatus, Customer, Vendor
from app.models.documents import Document
from app.models.expenses import Expense, ExpenseStatus
from app.models.invoices import Invoice, InvoiceStatus
from app.models.lines import InvoiceItem

S = ApprovalStatus
ORG = uuid.uuid4()
TODAY = date(2026, 12, 21)


def _invoice(**fields) -> Invoice:
    base = {
        "organization_id": ORG,
        "invoice_number": "INV-00001",
        "customer_id": uuid.uuid4(),
        "issue_date": TODAY,
        "due_date": TODAY + timedelta(days=30),
        "currency": "INR",
        "subtotal": D("1000.00"),
        "tax_total": D("180.00"),
        "total": D("1180.00"),
        "line_set_id": uuid.uuid4(),
    }
    return Invoice(**(base | fields))


def _line(invoice: Invoice, **fields) -> InvoiceItem:
    base = {
        "organization_id": ORG,
        "invoice_id": invoice.id,
        "line_set_id": invoice.line_set_id,
        "position": 1,
        "description": "Consulting",
        "quantity": D("1"),
        "unit_price": D("1000"),
        "tax_rate": D("18"),
        "line_subtotal": D("1000.00"),
        "line_tax": D("180.00"),
        "line_total": D("1180.00"),
    }
    return InvoiceItem(**(base | fields))


def _expense(**fields) -> Expense:
    base = {
        "organization_id": ORG,
        "expense_date": TODAY,
        "category": "Software",
        "currency": "INR",
        "subtotal": D("500"),
        "tax_total": D("0"),
        "total": D("500"),
        "line_set_id": uuid.uuid4(),
    }
    return Expense(**(base | fields))


def _request(status: ApprovalStatus = S.PENDING_APPROVAL) -> ApprovalRequest:
    return ApprovalRequest(
        organization_id=ORG,
        status=status,
        operation=Operation.APPROVE_INVOICE,
        entity="invoice",
        entity_id=uuid.uuid4(),
        entity_version=2,
        fingerprint="f",
        summary="Invoice INV-00001 · Acme",
        proposed_by="user:ada@example.com",
        submitted_at=utc_now(),
    )


# --- State machine ----------------------------------------------------------------------


def test_workflow_follows_the_plan_diagram():
    path = [
        S.RECEIVED,
        S.PROCESSING,
        S.PROPOSED,
        S.PENDING_APPROVAL,
        S.APPROVED,
        S.EXECUTING,
        S.EXECUTION_FAILED,
        S.EXECUTING,
        S.COMPLETED,
    ]
    for current, nxt in zip(path, path[1:], strict=False):
        assert advance(current, nxt) == nxt
    assert advance(S.PENDING_APPROVAL, S.REJECTED) == S.REJECTED


@pytest.mark.parametrize(
    ("current", "to"),
    [
        (S.PENDING_APPROVAL, S.COMPLETED),  # never skip execution
        (S.PENDING_APPROVAL, S.EXECUTING),  # never execute unapproved
        (S.REJECTED, S.APPROVED),
        (S.COMPLETED, S.EXECUTING),  # never execute twice
        (S.WITHDRAWN, S.PENDING_APPROVAL),
        (S.APPROVED, S.REJECTED),
    ],
)
def test_impossible_steps_are_refused(current, to):
    with pytest.raises(InvalidApprovalStep):
        advance(current, to)


def test_state_groups_are_consistent():
    assert set(TRANSITIONS) == set(S)
    assert {S.REJECTED, S.WITHDRAWN, S.SUPERSEDED} == FINAL
    assert all(S.SUPERSEDED in TRANSITIONS[s] or s in {S.RECEIVED, S.PROCESSING} for s in LIVE)
    assert OPEN.isdisjoint(FINAL)


def test_step_records_history_without_saving():
    request = _request()
    moved = step(request, S.REJECTED, "user:bob@example.com", "Wrong amount", reason="x")
    assert (moved.status, moved.reason, moved.version) == (S.REJECTED, "x", request.version)
    assert [(h.status, h.actor, h.note) for h in moved.history] == [
        (S.REJECTED, "user:bob@example.com", "Wrong amount")
    ]
    assert request.history == []  # the original is untouched


# --- Policy -------------------------------------------------------------------------------


def test_who_may_approve():
    managers, owners = ApprovalPolicy(), ApprovalPolicy(approvers=Approvers.OWNERS)
    assert may_approve(Role.OWNER, owners) and may_approve(Role.ADMIN, managers)
    assert not may_approve(Role.ADMIN, owners)
    assert not may_approve(Role.MEMBER, managers)


def test_self_approval_follows_the_policy():
    ada = Approver("user:ada@example.com", Role.OWNER)
    assert why_not_decide(ada, ada.actor, ApprovalPolicy()) is None
    four_eyes = ApprovalPolicy(self_approval=False)
    assert "someone else" in (why_not_decide(ada, ada.actor, four_eyes) or "")
    assert why_not_decide(ada, "user:bob@example.com", four_eyes) is None
    member = Approver("user:max@example.com", Role.MEMBER)
    assert "owners and admins" in (why_not_decide(member, "user:x", ApprovalPolicy()) or "")


# --- Snapshots ----------------------------------------------------------------------------


def test_fingerprint_covers_content_not_bookkeeping():
    inv = _invoice()
    base = invoice_snapshot(inv, [_line(inv)], "Acme")
    assert base.summary == "Invoice INV-00001 · Acme"
    assert base.payload["counterparty"] == "Acme" and base.payload["total"] == "1180"

    # Same amounts written differently, status, version, payments: same fingerprint.
    same = inv.model_copy(
        update={"total": D("1180"), "status": InvoiceStatus.APPROVED, "version": 9}
    )
    assert invoice_snapshot(same, [_line(inv)], "Renamed Ltd").fingerprint == base.fingerprint

    # Any change to what is billed: a different fingerprint.
    for changed, lines in [
        (inv.model_copy(update={"total": D("1181")}), [_line(inv)]),
        (inv.model_copy(update={"due_date": TODAY}), [_line(inv)]),
        (inv, [_line(inv, description="Hosting")]),
        (inv, [_line(inv), _line(inv, position=2)]),
    ]:
        assert invoice_snapshot(changed, lines, "Acme").fingerprint != base.fingerprint


def test_huge_payload_drops_lines_but_fingerprint_keeps_them():
    inv = _invoice()
    lines = [_line(inv, position=i, description="x" * 400) for i in range(1, 201)]
    snap = invoice_snapshot(inv, lines, "Acme")
    assert snap.payload["lines"] == [] and snap.payload["lines_omitted"] == 200
    assert len(str(snap.payload)) < MAX_PAYLOAD_CHARS
    fewer = invoice_snapshot(inv, lines[:-1], "Acme")
    assert fewer.fingerprint != snap.fingerprint


def test_expense_summary_names_the_bill():
    exp = _expense(reference="B-7")
    assert expense_snapshot(exp, [], "AWS").summary == "Expense B-7 · AWS"
    assert expense_snapshot(_expense(), [], None).summary == "Expense Software · no vendor"


# --- Checks -------------------------------------------------------------------------------


def test_invoice_checks_and_missing_information():
    customer = Customer(organization_id=ORG, name="Acme", currency="USD")
    inv = _invoice(customer_id=customer.id, due_date=TODAY - timedelta(days=1))
    twin = _invoice(
        customer_id=customer.id,
        invoice_number="INV-00002",
        status=InvoiceStatus.SENT,
        issue_date=TODAY - timedelta(days=3),
    )
    old_draft = _invoice(customer_id=customer.id, invoice_number="INV-00003")
    codes = [c.code for c in invoice_checks(inv, customer, [inv, twin, old_draft], TODAY)]
    assert codes == ["due_passed", "other_currency", "possible_duplicate"]
    assert invoice_missing(customer) == [
        "Customer email, needed to send the invoice.",
        "Customer billing address.",
    ]

    archived = customer.model_copy(update={"status": ContactStatus.ARCHIVED})
    assert [c.code for c in invoice_checks(_invoice(), archived, [], TODAY)][0] == (
        "customer_archived"
    )
    assert [c.code for c in invoice_checks(_invoice(), None, [], TODAY)] == ["customer_missing"]


def test_expense_checks_and_missing_information():
    vendor = Vendor(organization_id=ORG, name="AWS")
    exp = _expense(vendor_id=vendor.id, reference="b-7")
    same_bill = _expense(vendor_id=vendor.id, reference="B-7", expense_date=TODAY - timedelta(9))
    cancelled = _expense(vendor_id=vendor.id, status=ExpenseStatus.CANCELLED)
    checks = expense_checks(exp, vendor, [exp, same_bill, cancelled], TODAY)
    assert [c.code for c in checks] == ["possible_duplicate"]
    assert "same bill number" in checks[0].message
    assert expense_missing(exp) == ["Receipt or bill (no document attached)."]
    assert expense_missing(_expense()) == ["Vendor.", "Receipt or bill (no document attached)."]

    ahead = _expense(expense_date=TODAY + timedelta(days=2), total=D(0))
    assert [c.code for c in expense_checks(ahead, None, [], TODAY)] == [
        "zero_total",
        "future_date",
    ]


def _document(**extraction) -> Document:
    return Document(
        organization_id=ORG,
        file_name="bill.pdf",
        mime_type="application/pdf",
        size_bytes=10,
        sha256="0" * 64,
        drive_file_id="f",
        extraction=Extraction(document_type=DocumentType.PURCHASE_INVOICE, **extraction),
    )


def test_source_confidence():
    exp = _expense(reference="B-7")
    assert source_review(exp, None) is None

    clean = source_review(exp, _document(total="500.00", currency="inr", document_number="b-7"))
    assert clean and clean.confidence == Confidence.HIGH and clean.differences == []

    unsure = source_review(exp, _document(total="500", uncertain_fields=["total"]))
    assert unsure and unsure.confidence == Confidence.MEDIUM

    edited = source_review(
        exp, _document(total="550", issue_date="2026-12-20", document_number="B-8")
    )
    assert edited and edited.confidence == Confidence.LOW
    assert [d.split(":")[0] for d in edited.differences] == ["Total", "Date", "Bill number"]
