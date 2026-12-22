"""Status rules for invoices and expenses (decisions.md D-020).

Only drafts can be edited. Anything later is changed by an explicit action, so
an approval always refers to exactly what was reviewed (plan §7.3). Returning
to draft and cancelling are for owners and admins. Submitting and approving
belong to the approval workflow (D-027): only `services/approvals` performs
them, so every approval has a request, a decider and a history.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from app.core.errors import ConflictError, PermissionDeniedError
from app.models.expenses import ExpenseStatus
from app.models.invoices import Invoice, InvoiceStatus


class InvalidTransition(ConflictError):
    code = "invalid_transition"


class ApprovalRequired(ConflictError):
    code = "approval_required"


@dataclass(frozen=True)
class Transition[S: StrEnum]:
    allowed_from: frozenset[S]
    to: S
    managers_only: bool = False
    workflow: bool = False  # only through the approval workflow


class InvoiceAction(StrEnum):
    SUBMIT = "submit"
    APPROVE = "approve"
    RETURN_TO_DRAFT = "return_to_draft"
    MARK_SENT = "mark_sent"
    CANCEL = "cancel"


class ExpenseAction(StrEnum):
    SUBMIT = "submit"
    APPROVE = "approve"
    RETURN_TO_DRAFT = "return_to_draft"
    CANCEL = "cancel"


_I = InvoiceStatus
INVOICE_TRANSITIONS: dict[InvoiceAction, Transition[InvoiceStatus]] = {
    InvoiceAction.SUBMIT: Transition(frozenset({_I.DRAFT}), _I.PENDING_APPROVAL, workflow=True),
    InvoiceAction.APPROVE: Transition(
        frozenset({_I.PENDING_APPROVAL}), _I.APPROVED, managers_only=True, workflow=True
    ),
    InvoiceAction.RETURN_TO_DRAFT: Transition(
        frozenset({_I.PENDING_APPROVAL, _I.APPROVED}), _I.DRAFT, managers_only=True
    ),
    InvoiceAction.MARK_SENT: Transition(frozenset({_I.APPROVED}), _I.SENT),
    # Any payment moves an invoice to PARTIALLY_PAID / PAID, which can't be
    # cancelled: money received is never silently written off.
    InvoiceAction.CANCEL: Transition(
        frozenset({_I.DRAFT, _I.PENDING_APPROVAL, _I.APPROVED, _I.SENT}),
        _I.CANCELLED,
        managers_only=True,
    ),
}

_E = ExpenseStatus
EXPENSE_TRANSITIONS: dict[ExpenseAction, Transition[ExpenseStatus]] = {
    ExpenseAction.SUBMIT: Transition(frozenset({_E.DRAFT}), _E.PENDING_APPROVAL, workflow=True),
    ExpenseAction.APPROVE: Transition(
        frozenset({_E.PENDING_APPROVAL}), _E.APPROVED, managers_only=True, workflow=True
    ),
    ExpenseAction.RETURN_TO_DRAFT: Transition(
        frozenset({_E.PENDING_APPROVAL, _E.APPROVED}), _E.DRAFT, managers_only=True
    ),
    ExpenseAction.CANCEL: Transition(
        frozenset({_E.DRAFT, _E.PENDING_APPROVAL, _E.APPROVED}), _E.CANCELLED, managers_only=True
    ),
}

# Invoices can take payments once approved; Phase 8+ may record them automatically.
PAYABLE = frozenset({_I.APPROVED, _I.SENT, _I.PARTIALLY_PAID})


def transition[S: StrEnum](
    rules: dict[str, Transition[S]],
    action: str,
    current: S,
    *,
    is_manager: bool,
    via_workflow: bool = False,
) -> S:
    rule = rules[action]
    if rule.workflow and not via_workflow:
        raise ApprovalRequired(
            f"To {action.replace('_', ' ')}, use the approval workflow (Approvals).",
            details={"action": action},
        )
    if rule.managers_only and not is_manager:
        raise PermissionDeniedError(f"Only owners and admins can {action.replace('_', ' ')}.")
    if current not in rule.allowed_from:
        state = current.lower().replace("_", " ")
        raise InvalidTransition(
            f"Can't {action.replace('_', ' ')} a record that is {state}.",
            details={"action": action, "status": current},
        )
    return rule.to


def require_draft(status: StrEnum, entity: str) -> None:
    if status != "DRAFT":
        raise InvalidTransition(
            f"Only draft {entity}s can be edited. Return it to draft first.",
            details={"status": str(status)},
        )


def status_after_payment(total: Decimal, paid: Decimal) -> InvoiceStatus:
    return _I.PAID if paid >= total else _I.PARTIALLY_PAID


def is_overdue(invoice: Invoice, today: date) -> bool:
    return invoice.status in (_I.SENT, _I.PARTIALLY_PAID) and invoice.due_date < today


def display_status(invoice: Invoice, today: date) -> InvoiceStatus:
    return _I.OVERDUE if is_overdue(invoice, today) else invoice.status
