"""The approval workflow service on in-memory storage (plan §7.1–7.4)."""

import asyncio
import uuid

import pytest

from app.approvals.policy import ApprovalPolicy, Approver, Approvers
from app.approvals.workflow import InvalidApprovalStep, step
from app.core.errors import ConflictError, ExternalServiceError, PermissionDeniedError
from app.db.models import Role
from app.finance.lifecycle import InvoiceAction
from app.models.approvals import ApprovalEntity, ApprovalStatus
from app.models.invoices import Invoice, InvoiceStatus
from app.services.approvals.execution import execute
from app.services.approvals.service import ApprovalOutdated, ApprovalService, Filter
from app.services.approvals.targets import INVOICES
from app.services.finance.contacts import CustomerInput, customer_service
from app.services.finance.context import FinanceContext
from app.services.finance.invoices import InvoiceInput, InvoiceService
from tests.support import memory_context

S = ApprovalStatus
INVOICE = ApprovalEntity.INVOICE
ORG = uuid.uuid4()
OWNER = Approver("user:ada@example.com", Role.OWNER)
ADMIN = Approver("user:bob@example.com", Role.ADMIN)
MEMBER = Approver("user:max@example.com", Role.MEMBER)
LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}


def run(coro):
    return asyncio.run(coro)


def service(ctx: FinanceContext, person: Approver, **policy) -> ApprovalService:
    return ApprovalService(ctx, person, ApprovalPolicy(**policy))


async def draft_invoice(ctx: FinanceContext) -> Invoice:
    customer = await customer_service(ctx).create(CustomerInput(name="Acme Pvt Ltd"))
    data = {"customer_id": customer.id, "issue_date": "2026-12-01", "lines": [LINE]}
    return (await InvoiceService(ctx).create(InvoiceInput.model_validate(data))).invoice


async def stored(ctx: FinanceContext, invoice_id) -> Invoice:
    return await ctx.invoices.get(ORG, invoice_id)


class FlakyUpdates:
    """Wraps a repository; its next `fail` updates raise as Google would."""

    def __init__(self, inner, fail: int) -> None:
        self._inner, self.fail = inner, fail

    def __getattr__(self, name):
        return getattr(self._inner, name)

    async def update(self, record, *, expected_version):
        if self.fail:
            self.fail -= 1
            raise ExternalServiceError("Google Sheets is not responding.")
        return await self._inner.update(record, expected_version=expected_version)


def with_flaky_invoices(ctx: FinanceContext, fail: int) -> FinanceContext:
    from dataclasses import replace

    return replace(ctx, invoices=FlakyUpdates(ctx.invoices, fail))  # type: ignore[arg-type]


def test_submit_pins_the_reviewed_version_and_is_idempotent():
    async def scenario():
        ctx = memory_context(ORG, is_manager=False)
        inv = await draft_invoice(ctx)
        member = service(ctx, MEMBER)  # anyone may submit
        request = await member.submit(INVOICE, inv.id, version=1)
        record = await stored(ctx, inv.id)
        assert (record.status, record.version) == (InvoiceStatus.PENDING_APPROVAL, 2)
        assert (request.status, request.entity_version) == (S.PENDING_APPROVAL, 2)
        assert request.proposed_by == MEMBER.actor and request.summary.startswith("Invoice INV")
        assert request.payload["total"] == "3540" and len(request.payload["lines"]) == 1

        # A double click (same record version) returns the same request.
        again = await member.submit(INVOICE, inv.id, version=1)
        assert again.id == request.id and (await stored(ctx, inv.id)).version == 2
        assert len(await ctx.approvals.list(ORG)) == 1

    run(scenario())


def test_a_submit_interrupted_before_the_record_moved_is_finished_by_the_retry():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        flaky = with_flaky_invoices(ctx, fail=1)
        with pytest.raises(ExternalServiceError):
            await service(flaky, MEMBER).submit(INVOICE, inv.id, version=1)
        assert (await stored(ctx, inv.id)).status == InvoiceStatus.DRAFT  # request exists

        request = await service(flaky, MEMBER).submit(INVOICE, inv.id, version=1)
        assert (await stored(ctx, inv.id)).status == InvoiceStatus.PENDING_APPROVAL
        assert request.entity_version == 2 and len(await ctx.approvals.list(ORG)) == 1

    run(scenario())


def test_approval_executes_once_with_a_full_history():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        request = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=1)

        with pytest.raises(PermissionDeniedError):
            await service(ctx, MEMBER).approve(request.id, version=request.version)

        done = await service(ctx, OWNER).approve(request.id, version=request.version, note="OK")
        assert done.status == S.COMPLETED and done.executed_at is not None
        assert (done.decision, done.decided_by, done.attempts) == ("APPROVED", OWNER.actor, 1)
        assert [(h.status, h.actor) for h in done.history] == [
            (S.PENDING_APPROVAL, MEMBER.actor),
            (S.APPROVED, OWNER.actor),
            (S.EXECUTING, "user:test"),
            (S.COMPLETED, "user:test"),
        ]
        record = await stored(ctx, inv.id)
        assert (record.status, record.version) == (InvoiceStatus.APPROVED, 3)

        with pytest.raises(ConflictError):  # stale request version
            await service(ctx, OWNER).approve(request.id, version=request.version)
        with pytest.raises(InvalidApprovalStep):  # already decided
            await service(ctx, OWNER).approve(request.id, version=done.version)
        assert (await execute(ctx, request.id)).version == done.version  # no second run
        assert (await stored(ctx, inv.id)).version == 3

    run(scenario())


def test_four_eyes_and_owner_only_policies():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        four_eyes = {"self_approval": False}
        with pytest.raises(PermissionDeniedError, match="someone else"):
            await service(ctx, OWNER, **four_eyes).approve_record(INVOICE, inv.id, version=1)
        assert await ctx.approvals.list(ORG) == []  # refused before anything was written

        request = await service(ctx, OWNER, **four_eyes).submit(INVOICE, inv.id, version=1)
        with pytest.raises(PermissionDeniedError):
            await service(ctx, OWNER, **four_eyes).approve(request.id, version=1)
        with pytest.raises(PermissionDeniedError, match="Only the owner"):
            await service(ctx, ADMIN, approvers=Approvers.OWNERS).approve(request.id, version=1)
        done = await service(ctx, ADMIN, **four_eyes).approve(request.id, version=1)
        assert done.status == S.COMPLETED and done.decided_by == ADMIN.actor

    run(scenario())


def test_approve_on_a_draft_submits_and_approves_at_once():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        done = await service(ctx, OWNER).approve_record(INVOICE, inv.id, version=1)
        assert done.status == S.COMPLETED and done.proposed_by == done.decided_by == OWNER.actor
        assert (await stored(ctx, inv.id)).status == InvoiceStatus.APPROVED

    run(scenario())


def test_reject_returns_the_record_to_draft_for_another_try():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        request = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=1)
        rejected = await service(ctx, OWNER).reject(request.id, version=1, reason="Wrong rate")
        assert (rejected.status, rejected.decision, rejected.reason) == (
            S.REJECTED,
            "REJECTED",
            "Wrong rate",
        )
        record = await stored(ctx, inv.id)
        assert (record.status, record.version) == (InvoiceStatus.DRAFT, 3)

        second = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=3)
        assert second.id != request.id and second.entity_version == 4
        assert [r.id for r in await service(ctx, OWNER).search(group=Filter.OPEN)] == [second.id]

    run(scenario())


def test_withdraw_by_the_submitter_or_an_approver_only():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        request = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=1)
        other = Approver("user:eve@example.com", Role.MEMBER)
        with pytest.raises(PermissionDeniedError):
            await service(ctx, other).withdraw(request.id, version=1)
        view = await service(ctx, other).get(request.id)
        assert (view.allowed.approve, view.allowed.withdraw) == (False, False)
        assert view.allowed.reason == "Only owners and admins approve."

        withdrawn = await service(ctx, MEMBER).withdraw(request.id, version=1, reason="Typo")
        assert withdrawn.status == S.WITHDRAWN
        assert (await stored(ctx, inv.id)).status == InvoiceStatus.DRAFT

    run(scenario())


def test_a_record_changed_after_review_cannot_be_approved():
    """An edit made directly in the spreadsheet keeps the version but changes the
    content; the fingerprint catches it and the request is superseded."""

    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        request = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=1)
        record = await stored(ctx, inv.id)
        ctx.invoices._records[inv.id] = record.model_copy(update={"due_date": record.issue_date})  # type: ignore[attr-defined]

        view = await service(ctx, OWNER).get(request.id)
        assert view.changed and view.allowed.approve
        with pytest.raises(ApprovalOutdated):
            await service(ctx, OWNER).approve(request.id, version=1)
        superseded = await ctx.approvals.get(ORG, request.id)
        assert superseded.status == S.SUPERSEDED and "changed" in (superseded.reason or "")
        assert (await stored(ctx, inv.id)).status == InvoiceStatus.PENDING_APPROVAL

    run(scenario())


def test_failed_execution_is_recorded_and_retried():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        request = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=1)
        flaky = with_flaky_invoices(ctx, fail=1)

        failed = await service(flaky, OWNER).approve(request.id, version=1)
        assert failed.status == S.EXECUTION_FAILED and failed.attempts == 1
        assert failed.execution_error == "Google Sheets is not responding."
        assert (await stored(ctx, inv.id)).status == InvoiceStatus.PENDING_APPROVAL
        view = await service(ctx, OWNER).get(request.id)
        assert view.allowed.retry and not view.allowed.approve
        with pytest.raises(PermissionDeniedError):
            await service(ctx, MEMBER).retry(request.id, version=failed.version)

        done = await service(flaky, OWNER).retry(request.id, version=failed.version)
        assert (done.status, done.attempts, done.execution_error) == (S.COMPLETED, 2, None)
        assert (await stored(ctx, inv.id)).status == InvoiceStatus.APPROVED

    run(scenario())


def test_an_interrupted_execution_is_resumed_without_applying_twice():
    """The process died after approving the record but before saving COMPLETED."""

    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        request = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=1)
        request = await ctx.approvals.update(
            step(request, S.APPROVED, OWNER.actor), expected_version=request.version
        )
        request = await ctx.approvals.update(
            step(request, S.EXECUTING, OWNER.actor, attempts=1), expected_version=request.version
        )
        await INVOICES.move(ctx, await stored(ctx, inv.id), "approve")  # applied, then crash

        done = await execute(ctx, request.id)
        assert done.status == S.COMPLETED and done.attempts == 2
        assert [h.note for h in done.history[-2:]] == [
            "Resuming an interrupted attempt.",
            "Applied by an earlier attempt.",
        ]
        record = await stored(ctx, inv.id)
        assert (record.status, record.version) == (InvoiceStatus.APPROVED, 3)  # one write

    run(scenario())


def test_reopening_an_approved_record_invalidates_its_approval():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        done = await service(ctx, OWNER).approve_record(INVOICE, inv.id, version=1)
        await InvoiceService(ctx).act(inv.id, InvoiceAction.RETURN_TO_DRAFT, version=3)
        request = await ctx.approvals.get(ORG, done.id)
        assert request.status == S.SUPERSEDED
        assert request.reason == "The invoice was returned to draft after it was submitted."
        view = await service(ctx, OWNER).get(done.id)
        assert view.allowed == type(view.allowed)()  # nothing left to do

    run(scenario())


def test_review_view_shows_checks_and_what_is_missing():
    async def scenario():
        ctx = memory_context(ORG)
        inv = await draft_invoice(ctx)
        request = await service(ctx, MEMBER).submit(INVOICE, inv.id, version=1)
        view = await service(ctx, OWNER).get(request.id)
        assert not view.changed and view.loaded is not None
        assert view.loaded.record.status == InvoiceStatus.PENDING_APPROVAL
        assert "possible_duplicate" not in [c.code for c in view.checks]
        assert view.missing[0].startswith("Customer email")
        assert view.source is None

    run(scenario())
