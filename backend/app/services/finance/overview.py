"""The Overview screen and the sidebar's counts (plan §9.1).

`overview` reads each tab once, concurrently, and derives three things from
the same snapshot: the money figures (summary.py), what is waiting for a
person, and a feed of recent activity. `attention` is the cheap subset the
sidebar asks for: three tabs, no money.

Activity is derived from the records themselves (their `updated_at`, and an
approval's step history), not from the AuditLog tab: the records already say
what happened and to what, in words a person can read, and reading them is
one request per tab that the overview needs anyway.
"""

import asyncio
import dataclasses
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.approvals.workflow import OPEN
from app.finance.banking import balance
from app.models.approvals import ApprovalRequest, ApprovalStatus
from app.models.banking import AccountKind, AccountStatus
from app.models.documents import Document, DocumentStatus, ProcessingStatus
from app.models.expenses import Expense
from app.models.invoices import Invoice
from app.models.messages import Message, MessageStatus
from app.models.reimbursements import ReimbursementStatus
from app.services.finance.context import FinanceContext
from app.services.finance.summary import FinanceSummary, summarise_records
from app.storage.sheets_repository import SpreadsheetNeedsRepair

logger = logging.getLogger(__name__)

ACTIVITY_LIMIT = 12

_WAITING_MESSAGES = frozenset({MessageStatus.NEEDS_REVIEW, MessageStatus.FAILED})
_WAITING_DOCUMENTS = frozenset({ProcessingStatus.NEEDS_REVIEW, ProcessingStatus.FAILED})


@dataclass
class Attention:
    """Things waiting for a person. Messages count only when the viewer may see them."""

    approvals: int = 0  # requests waiting for a decision
    messages: int = 0  # Inbox: a draft to confirm, or a failure
    documents: int = 0  # uploads read and waiting for review, or failed
    reimbursements: int = 0  # claims waiting for an owner or admin (D-049)

    @property
    def inbox(self) -> int:
        return self.messages + self.documents


@dataclass
class ActivityItem:
    at: datetime
    kind: str  # invoice | expense | approval | document | message
    id: UUID  # of the record to open
    title: str
    detail: str
    status: str | None = None
    amount: Decimal | None = None
    currency: str | None = None


@dataclass
class AccountBalance:
    id: UUID
    name: str
    kind: AccountKind
    currency: str
    balance: Decimal
    is_default: bool


@dataclass
class Overview:
    summary: FinanceSummary
    attention: Attention
    activity: list[ActivityItem] = field(default_factory=list)
    # Active bank and cash accounts (D-047); None if they couldn't be read.
    accounts: list[AccountBalance] | None = None


def _viewer(ctx: FinanceContext) -> str:
    return ctx.actor.removeprefix("user:").lower()


def _visible(ctx: FinanceContext, m: Message) -> bool:
    # Same rule as the Inbox (channels/messages.py): managers see everything.
    return ctx.is_manager or (m.member or "") == _viewer(ctx)


def _attention(
    ctx: FinanceContext,
    approvals: list[ApprovalRequest],
    documents: list[Document],
    messages: list[Message],
) -> Attention:
    return Attention(
        approvals=sum(1 for a in approvals if a.status in OPEN),
        messages=sum(
            1 for m in messages if m.processing_status in _WAITING_MESSAGES and _visible(ctx, m)
        ),
        documents=sum(
            1
            for d in documents
            if d.status == DocumentStatus.ACTIVE and d.processing_status in _WAITING_DOCUMENTS
        ),
    )


async def attention(ctx: FinanceContext) -> Attention:
    org = ctx.organization_id
    approvals, documents, messages = await asyncio.gather(
        ctx.approvals.list(org), ctx.documents.list(org), ctx.messages.list(org)
    )
    found = _attention(ctx, approvals, documents, messages)
    if not ctx.is_manager:
        return found
    try:
        claims = await ctx.reimbursements.list(org)
    except SpreadsheetNeedsRepair:
        return found  # an older sheet, before its Reimbursements tab is added
    waiting = sum(1 for c in claims if c.status == ReimbursementStatus.SUBMITTED)
    return dataclasses.replace(found, reimbursements=waiting)


async def overview(ctx: FinanceContext, *, limit: int = ACTIVITY_LIMIT) -> Overview:
    org = ctx.organization_id
    (
        invoices,
        expenses,
        customers,
        vendors,
        approvals,
        documents,
        messages,
    ) = await asyncio.gather(
        ctx.invoices.list(org),
        ctx.expenses.list(org),
        ctx.customers.list(org),
        ctx.vendors.list(org),
        ctx.approvals.list(org),
        ctx.documents.list(org),
        ctx.messages.list(org),
    )
    summary = summarise_records(
        invoices=invoices,
        expenses=expenses,
        customers=customers,
        vendors=vendors,
        today=ctx.today(),
        base=ctx.base_currency,
    )
    names = {c.id: c.name for c in [*customers, *vendors]}
    items = [
        *(_invoice(i, names) for i in invoices),
        *(_expense(e, names) for e in expenses),
        *(item for a in approvals for item in _approval_steps(a)),
        *(_document(d) for d in documents if d.message_id is None),
        *(
            _message(m)
            for m in messages
            if m.processing_status != MessageStatus.IGNORED and _visible(ctx, m)
        ),
    ]
    items.sort(key=lambda i: i.at, reverse=True)
    return Overview(
        summary=summary,
        attention=_attention(ctx, approvals, documents, messages),
        activity=items[:limit],
        accounts=await _accounts(ctx),
    )


async def _accounts(ctx: FinanceContext) -> list[AccountBalance] | None:
    """Balances for the overview. Never fails the overview: a sheet that has
    not been upgraded yet (D-047) simply shows no accounts."""
    org = ctx.organization_id
    try:
        accounts, transactions = await asyncio.gather(
            ctx.bank_accounts.list(org), ctx.bank_transactions.list(org)
        )
    except Exception:
        logger.warning("bank accounts unreadable", exc_info=True)
        return None
    return [
        AccountBalance(
            a.id, a.name, a.kind, a.currency, balance(a, transactions).balance, a.is_default
        )
        for a in sorted(accounts, key=lambda a: (not a.is_default, a.created_at))
        if a.status == AccountStatus.ACTIVE
    ]


# --- Activity items -------------------------------------------------------------------


def _changed(version: int) -> str:
    return "Created" if version == 1 else "Updated"


def _invoice(i: Invoice, names: dict[UUID, str]) -> ActivityItem:
    customer = names.get(i.customer_id, "unknown customer")
    return ActivityItem(
        at=i.updated_at,
        kind="invoice",
        id=i.id,
        title=f"Invoice {i.invoice_number} · {customer}",
        detail=_changed(i.version),
        status=i.status,
        amount=i.total,
        currency=i.currency,
    )


def _expense(e: Expense, names: dict[UUID, str]) -> ActivityItem:
    vendor = names.get(e.vendor_id) if e.vendor_id else None
    return ActivityItem(
        at=e.updated_at,
        kind="expense",
        id=e.id,
        title=f"Expense · {vendor or e.category}",
        detail=_changed(e.version),
        status=e.status,
        amount=e.total,
        currency=e.currency,
    )


_STEP_WORDS = {
    ApprovalStatus.PENDING_APPROVAL: "Submitted for approval",
    ApprovalStatus.APPROVED: "Approved",
    ApprovalStatus.REJECTED: "Rejected",
    ApprovalStatus.WITHDRAWN: "Withdrawn",
    ApprovalStatus.SUPERSEDED: "Superseded by a change",
    ApprovalStatus.COMPLETED: "Applied to the books",
    ApprovalStatus.EXECUTION_FAILED: "Could not be applied",
}


def _approval_steps(a: ApprovalRequest) -> list[ActivityItem]:
    """One item per meaningful step: who submitted, who decided, when it was applied."""
    return [
        ActivityItem(
            at=step.at,
            kind="approval",
            id=a.id,
            title=a.summary,
            detail=f"{_STEP_WORDS[step.status]} by {_person(step.actor)}",
            status=step.status,
        )
        for step in a.history
        if step.status in _STEP_WORDS
    ]


def _person(actor: str) -> str:
    kind, _, who = actor.partition(":")
    return "Datadensity office" if kind == "system" else (who or actor)


def _document(d: Document) -> ActivityItem:
    return ActivityItem(
        at=d.updated_at,
        kind="document",
        id=d.id,
        title=d.file_name,
        detail="Document " + d.processing_status.lower().replace("_", " "),
        status=d.processing_status,
    )


_CHANNEL_NAMES = {"gmail": "Email", "slack": "Slack message", "whatsapp": "WhatsApp message"}


def _message(m: Message) -> ActivityItem:
    sender = m.sender_name or m.sender
    return ActivityItem(
        at=m.received_at,
        kind="message",
        id=m.id,
        title=m.subject or (m.summary or m.content[:80]),
        detail=f"{_CHANNEL_NAMES.get(m.channel, 'Message')} from {sender}",
        status=m.processing_status,
    )
