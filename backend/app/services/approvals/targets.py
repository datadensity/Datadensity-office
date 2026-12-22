"""The records an approval can be about, behind one small interface.

A target reads a record with its lines and counterparty, describes it
(snapshot + fingerprint), and moves it through its own life cycle. Moves use
the finance life-cycle rules (`finance/lifecycle.py`) with `via_workflow=True`:
the workflow is the only caller allowed to submit and approve.
"""

import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.approvals.snapshot import Snapshot, expense_snapshot, invoice_snapshot
from app.finance.lifecycle import EXPENSE_TRANSITIONS, INVOICE_TRANSITIONS, transition
from app.models.approvals import ApprovalEntity, Operation
from app.models.contacts import Contact
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.lines import ExpenseItem, InvoiceItem, LineItem
from app.services.finance.context import FinanceContext
from app.services.finance.lines import LineSets
from app.storage.base import Repository

Record = Invoice | Expense


@dataclass(frozen=True)
class Loaded:
    record: Record
    lines: list[LineItem]
    party: Contact | None
    snapshot: Snapshot


@dataclass(frozen=True)
class Target:
    entity: ApprovalEntity
    operation: Operation
    rules: dict[Any, Any]
    repo: Callable[[FinanceContext], Repository[Any]]
    lines: Callable[[FinanceContext], LineSets[Any]]
    party_id: Callable[[Any], UUID | None]
    party_repo: Callable[[FinanceContext], Repository[Any]]
    describe: Callable[[Any, Sequence[LineItem], str | None], Snapshot]

    async def load(self, ctx: FinanceContext, record_id: UUID) -> Loaded:
        record = await self.repo(ctx).get(ctx.organization_id, record_id)
        lines = await self.lines(ctx).read(record.id, record.line_set_id)
        party: Contact | None = None
        if (party_id := self.party_id(record)) is not None:
            with contextlib.suppress(Exception):  # shown as "can't be found"
                party = await self.party_repo(ctx).get(ctx.organization_id, party_id)
        snapshot = self.describe(record, lines, party.name if party else None)
        return Loaded(record, lines, party, snapshot)

    async def move(self, ctx: FinanceContext, record: Record, action: str) -> Record:
        """Apply a life-cycle action, version-checked against `record`."""
        status = transition(self.rules, action, record.status, is_manager=True, via_workflow=True)
        return await self.repo(ctx).update(
            record.model_copy(update={"status": status}), expected_version=record.version
        )


INVOICES = Target(
    entity=ApprovalEntity.INVOICE,
    operation=Operation.APPROVE_INVOICE,
    rules=INVOICE_TRANSITIONS,
    repo=lambda ctx: ctx.invoices,
    lines=lambda ctx: LineSets(ctx.organization_id, ctx.invoice_items, InvoiceItem, "invoice_id"),
    party_id=lambda r: r.customer_id,
    party_repo=lambda ctx: ctx.customers,
    describe=invoice_snapshot,
)

EXPENSES = Target(
    entity=ApprovalEntity.EXPENSE,
    operation=Operation.APPROVE_EXPENSE,
    rules=EXPENSE_TRANSITIONS,
    repo=lambda ctx: ctx.expenses,
    lines=lambda ctx: LineSets(ctx.organization_id, ctx.expense_items, ExpenseItem, "expense_id"),
    party_id=lambda r: r.vendor_id,
    party_repo=lambda ctx: ctx.vendors,
    describe=expense_snapshot,
)

TARGETS: dict[ApprovalEntity, Target] = {t.entity: t for t in (INVOICES, EXPENSES)}
