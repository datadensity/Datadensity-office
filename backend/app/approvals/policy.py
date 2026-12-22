"""Who may decide an approval request (plan §7.3).

Each organisation chooses who approves (owners only, or owners and admins) and
whether someone may approve what they submitted themselves. Members never
approve. The owner alone changes the policy (organization_service.py).
"""

from dataclasses import dataclass
from enum import StrEnum

from app.core.errors import PermissionDeniedError
from app.db.models import Role


class Approvers(StrEnum):
    OWNERS = "OWNERS"
    MANAGERS = "MANAGERS"  # owners and admins


@dataclass(frozen=True)
class ApprovalPolicy:
    approvers: Approvers = Approvers.MANAGERS
    # Off: a second person must approve (four-eyes). On by default, so an
    # organisation of one can work at all.
    self_approval: bool = True


@dataclass(frozen=True)
class Approver:
    """The person acting on a request."""

    actor: str  # "user:<email>", as in the audit log
    role: Role


def may_approve(role: Role, policy: ApprovalPolicy) -> bool:
    if role == Role.OWNER:
        return True
    return role == Role.ADMIN and policy.approvers == Approvers.MANAGERS


def why_not_decide(person: Approver, proposed_by: str, policy: ApprovalPolicy) -> str | None:
    """None if `person` may approve or reject a request `proposed_by` submitted;
    otherwise the reason, in words for the person."""
    if not may_approve(person.role, policy):
        return (
            "Only the owner approves in this organisation."
            if policy.approvers == Approvers.OWNERS
            else "Only owners and admins approve."
        )
    if person.actor == proposed_by and not policy.self_approval:
        return "Your organisation requires someone else to approve what you submit."
    return None


def require_decider(person: Approver, proposed_by: str, policy: ApprovalPolicy) -> None:
    reason = why_not_decide(person, proposed_by, policy)
    if reason:
        raise PermissionDeniedError(reason)
