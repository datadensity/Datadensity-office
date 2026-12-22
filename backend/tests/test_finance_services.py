"""Finance services on in-memory storage: business rules without Google."""

import asyncio
import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.approvals.policy import ApprovalPolicy, Approver
from app.core.errors import ConflictError, DomainValidationError, PermissionDeniedError
from app.db.models import Role
from app.finance.lifecycle import ApprovalRequired, ExpenseAction, InvalidTransition, InvoiceAction
from app.models.approvals import ApprovalEntity
from app.models.contacts import Customer
from app.models.invoices import InvoiceStatus
from app.services.approvals.service import ApprovalService
from app.services.finance.contacts import (
    CustomerInput,
    PossibleDuplicate,
    VendorInput,
    customer_service,
    vendor_service,
)
from app.services.finance.context import FinanceContext
from app.services.finance.expenses import ExpenseInput, ExpenseService, PaymentStatusInput
from app.services.finance.invoices import (
    DuplicateInvoiceNumber,
    InvoiceInput,
    InvoiceService,
    PaymentInput,
)
from app.services.finance.summary import summarise
from tests.support import memory_context  # noqa: E402

ORG = uuid.uuid4()


def context(*, is_manager: bool = True, base_currency: str = "INR") -> FinanceContext:
    return memory_context(ORG, is_manager=is_manager, base_currency=base_currency)


async def approve(ctx: FinanceContext, entity: str, record_id, version: int) -> None:
    """Approve a draft through the workflow, as the owner (self-approval allowed)."""
    service = ApprovalService(ctx, Approver("user:test", Role.OWNER), ApprovalPolicy())
    await service.approve_record(ApprovalEntity(entity), record_id, version=version)


def run(coro):
    return asyncio.run(coro)


LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}


def invoice_input(customer_id, **overrides) -> InvoiceInput:
    data = {"customer_id": customer_id, "issue_date": "2026-12-01", "lines": [LINE]}
    return InvoiceInput.model_validate(data | overrides)


async def a_customer(ctx, **fields) -> Customer:
    return await customer_service(ctx).create(
        CustomerInput.model_validate({"name": "Acme Pvt Ltd"} | fields)
    )


# --- Contacts ---------------------------------------------------------------------------


def test_contact_duplicates_are_flagged_with_reasons_and_can_be_overridden():
    async def scenario():
        ctx = context()
        customers = customer_service(ctx)
        first = await a_customer(ctx, email="ap@acme.test", tax_id="GST-1")

        with pytest.raises(PossibleDuplicate) as exc:
            await customers.create(CustomerInput(name="ACME LIMITED"))
        match = exc.value.details["matches"][0]
        assert match["id"] == str(first.id) and match["reasons"] == ["name"]

        with pytest.raises(PossibleDuplicate):
            await customers.create(CustomerInput(name="Different", tax_id="gst 1"))

        # Updating a record never conflicts with itself.
        await customers.update(first.id, CustomerInput(name="Acme Pvt Ltd", phone="123"), version=1)
        second = await customers.create(CustomerInput(name="Acme"), allow_duplicate=True)
        assert second.id != first.id

    run(scenario())


def test_archive_hides_and_blocks_new_use_but_keeps_record():
    async def scenario():
        ctx = context()
        customers = customer_service(ctx)
        c = await a_customer(ctx)
        archived = await customers.set_archived(c.id, True, version=c.version)
        assert await customers.search() == []
        assert await customers.search(include_archived=True) == [archived]
        with pytest.raises(ConflictError, match="archived"):
            await InvoiceService(ctx).create(invoice_input(c.id))

        member = context(is_manager=False)
        with pytest.raises(PermissionDeniedError):
            await customer_service(member).set_archived(c.id, True, version=1)

    run(scenario())


def test_search_matches_name_email_tax_id():
    async def scenario():
        ctx = context()
        await a_customer(ctx, email="ap@acme.test")
        await customer_service(ctx).create(CustomerInput(name="Globex"))
        assert [c.name for c in await customer_service(ctx).search(q="ACME.TEST")] == [
            "Acme Pvt Ltd"
        ]
        assert len(await customer_service(ctx).search()) == 2

    run(scenario())


# --- Invoices ---------------------------------------------------------------------------


def test_create_invoice_computes_amounts_numbers_and_defaults():
    async def scenario():
        ctx = context()
        customer = await a_customer(ctx, payment_terms_days=15, currency="USD")
        invoices = InvoiceService(ctx)
        view = await invoices.create(invoice_input(customer.id))
        inv = view.invoice
        assert inv.invoice_number == "INV-00001"
        assert inv.currency == "USD"  # from the customer
        assert inv.due_date == date(2026, 12, 16)  # issue + customer's 15 days
        assert (inv.subtotal, inv.tax_total, inv.total) == (D("3000.00"), D("540.00"), D("3540.00"))
        assert inv.status == InvoiceStatus.DRAFT and inv.source == "manual"
        assert [line.line_total for line in view.lines] == [D("3540.00")]

        second = await invoices.create(invoice_input(customer.id))
        assert second.invoice.invoice_number == "INV-00002"
        with pytest.raises(DuplicateInvoiceNumber):
            await invoices.create(invoice_input(customer.id, invoice_number="inv-00001"))

        detail = await invoices.get(inv.id)
        assert detail.customer == customer and len(detail.lines) == 1

    run(scenario())


def test_due_date_before_issue_date_is_rejected():
    async def scenario():
        ctx = context()
        c = await a_customer(ctx)
        with pytest.raises(DomainValidationError, match="due date"):
            await InvoiceService(ctx).create(invoice_input(c.id, due_date="2026-11-30"))

    run(scenario())


def test_editing_replaces_lines_and_prunes_the_old_set():
    async def scenario():
        ctx = context()
        c = await a_customer(ctx)
        invoices = InvoiceService(ctx)
        created = (await invoices.create(invoice_input(c.id))).invoice
        two_lines = [LINE, {"description": "Hosting", "unit_price": "100"}]
        edited = await invoices.update(
            created.id, invoice_input(c.id, lines=two_lines), version=created.version
        )
        assert edited.invoice.version == 2
        assert edited.invoice.total == D("3640.00")
        assert edited.invoice.invoice_number == created.invoice_number  # kept
        items = await ctx.invoice_items.list(ORG)
        assert {i.line_set_id for i in items} == {edited.invoice.line_set_id}
        assert [i.description for i in sorted(items, key=lambda i: i.position)] == [
            "Consulting",
            "Hosting",
        ]

        with pytest.raises(ConflictError, match="changed by someone else"):
            await invoices.update(created.id, invoice_input(c.id), version=1)
        # The stale edit wrote nothing.
        assert len(await ctx.invoice_items.list(ORG)) == 2

    run(scenario())


def test_lifecycle_payments_and_cancellation():
    async def scenario():
        ctx = context()
        c = await a_customer(ctx)
        svc = InvoiceService(ctx)
        inv = (await svc.create(invoice_input(c.id))).invoice

        with pytest.raises(InvalidTransition):  # not approved yet
            await svc.record_payment(inv.id, PaymentInput(amount=D(1), version=inv.version))

        with pytest.raises(ApprovalRequired):  # only through the workflow
            await svc.act(inv.id, InvoiceAction.APPROVE, version=inv.version)
        await approve(ctx, "invoice", inv.id, inv.version)
        inv = (await svc.get(inv.id)).invoice
        assert (inv.status, inv.version) == (InvoiceStatus.APPROVED, 3)
        with pytest.raises(InvalidTransition, match="draft"):
            await svc.update(inv.id, invoice_input(c.id), version=inv.version)
        inv = (await svc.act(inv.id, InvoiceAction.MARK_SENT, version=inv.version)).invoice
        assert inv.status == InvoiceStatus.SENT

        with pytest.raises(DomainValidationError, match="more than"):
            await svc.record_payment(inv.id, PaymentInput(amount=D("9999"), version=inv.version))
        with pytest.raises(DomainValidationError, match="decimal places"):
            await svc.record_payment(inv.id, PaymentInput(amount=D("1.005"), version=inv.version))

        inv = (
            await svc.record_payment(inv.id, PaymentInput(amount=D("1000"), version=inv.version))
        ).invoice
        assert inv.status == InvoiceStatus.PARTIALLY_PAID and inv.balance == D("2540.00")
        with pytest.raises(InvalidTransition, match="partially paid"):
            await svc.act(inv.id, InvoiceAction.CANCEL, version=inv.version)
        inv = (
            await svc.record_payment(inv.id, PaymentInput(amount=D("2540"), version=inv.version))
        ).invoice
        assert inv.status == InvoiceStatus.PAID

        member = InvoiceService(context(is_manager=False))
        with pytest.raises(PermissionDeniedError):
            await member.record_payment(inv.id, PaymentInput(amount=D(1), version=inv.version))

    run(scenario())


def test_idempotent_create_returns_the_first_invoice():
    async def scenario():
        ctx = context()
        c = await a_customer(ctx)
        svc = InvoiceService(ctx)
        a = await svc.create(invoice_input(c.id), idempotency_key="form-1")
        b = await svc.create(invoice_input(c.id), idempotency_key="form-1")
        assert a.invoice.id == b.invoice.id
        assert len(await ctx.invoices.list(ORG)) == 1
        assert len(await ctx.invoice_items.list(ORG)) == 1  # no orphan lines either

    run(scenario())


def test_concurrent_creates_get_distinct_numbers():
    async def scenario():
        ctx = context()
        c = await a_customer(ctx)
        svc = InvoiceService(ctx)
        views = await asyncio.gather(*(svc.create(invoice_input(c.id)) for _ in range(5)))
        assert sorted(v.invoice.invoice_number for v in views) == [
            f"INV-0000{n}" for n in range(1, 6)
        ]

    run(scenario())


def test_customer_history_totals_per_currency():
    async def scenario():
        ctx = context()
        c = await a_customer(ctx)
        svc = InvoiceService(ctx)
        draft = (await svc.create(invoice_input(c.id))).invoice  # drafts don't count
        sent = (await svc.create(invoice_input(c.id, currency="USD"))).invoice
        await approve(ctx, "invoice", sent.id, 1)
        sent = (await svc.get(sent.id)).invoice
        await svc.record_payment(sent.id, PaymentInput(amount=D("40"), version=sent.version))
        views, totals = await svc.for_customer(c.id)
        assert {v.invoice.id for v in views} == {draft.id, sent.id}
        assert [(t.currency, t.invoiced, t.paid, t.outstanding) for t in totals] == [
            ("USD", D("3540.00"), D("40"), D("3500.00"))
        ]

    run(scenario())


# --- Expenses ---------------------------------------------------------------------------


def expense_input(vendor_id=None, **overrides) -> ExpenseInput:
    data = {
        "vendor_id": vendor_id,
        "expense_date": "2026-12-05",
        "category": "Software and subscriptions",
        "lines": [{"description": "Licence", "unit_price": "999", "tax_rate": "18"}],
    }
    return ExpenseInput.model_validate(data | overrides)


def test_expense_duplicates_by_reference_or_date_and_amount():
    async def scenario():
        ctx = context()
        vendor = await vendor_service(ctx).create(VendorInput(name="Cloudy"))
        svc = ExpenseService(ctx)
        first = await svc.create(expense_input(vendor.id, reference="BILL-7"))
        assert first.expense.total == D("1178.82")

        with pytest.raises(PossibleDuplicate) as exc:
            await svc.create(
                expense_input(vendor.id, reference="bill-7", expense_date="2026-12-09")
            )
        assert exc.value.details["matches"][0]["reasons"] == ["same_reference"]

        with pytest.raises(PossibleDuplicate) as exc:
            await svc.create(expense_input(vendor.id))
        assert exc.value.details["matches"][0]["reasons"] == ["same_date_and_amount"]

        await svc.create(expense_input(vendor.id), allow_duplicate=True)
        # Cancelled expenses don't count, and other vendors don't count.
        other = await vendor_service(ctx).create(VendorInput(name="Other"))
        await svc.create(expense_input(other.id, reference="BILL-7"))

    run(scenario())


def test_expense_category_must_be_known():
    with pytest.raises(ValueError, match="category"):
        expense_input(category="Snacks")


def test_expense_lifecycle_and_payment_status():
    async def scenario():
        ctx = context()
        svc = ExpenseService(ctx)
        e = (await svc.create(expense_input())).expense
        assert e.currency == "INR"  # no vendor: organisation currency
        with pytest.raises(ApprovalRequired):
            await svc.act(e.id, ExpenseAction.SUBMIT, version=1)
        await approve(ctx, "expense", e.id, 1)
        e = (await svc.get(e.id)).expense
        e = (
            await svc.set_payment_status(
                e.id, PaymentStatusInput(payment_status="PAID", version=e.version)
            )
        ).expense
        assert (e.status, e.payment_status) == ("APPROVED", "PAID")
        e = (await svc.act(e.id, ExpenseAction.CANCEL, version=e.version)).expense
        with pytest.raises(InvalidTransition):
            await svc.set_payment_status(
                e.id, PaymentStatusInput(payment_status="UNPAID", version=e.version)
            )

    run(scenario())


def test_summary_groups_by_currency_and_counts_work():
    async def scenario():
        ctx = context()
        today = ctx.today()
        c = await a_customer(ctx)
        svc = InvoiceService(ctx)
        late = (
            await svc.create(
                invoice_input(
                    c.id,
                    issue_date=(today - timedelta(days=40)).isoformat(),
                    due_date=(today - timedelta(days=10)).isoformat(),
                )
            )
        ).invoice
        await approve(ctx, "invoice", late.id, 1)
        late = (await svc.get(late.id)).invoice
        await svc.act(late.id, InvoiceAction.MARK_SENT, version=late.version)
        await svc.create(invoice_input(c.id))  # a draft
        await ExpenseService(ctx).create(
            expense_input(expense_date=today.isoformat(), currency="USD")
        )

        s = await summarise(ctx)
        assert (s.overdue_invoices, s.draft_invoices, s.customers) == (1, 1, 1)
        by_currency = {f.currency: f for f in s.currencies}
        assert s.currencies[0].currency == "INR"  # base currency first
        assert by_currency["INR"].receivable == by_currency["INR"].overdue == D("3540.00")
        assert by_currency["USD"].expenses_this_month == D("1178.82")

    run(scenario())
