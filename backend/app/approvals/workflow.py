"""The approval workflow's state machine (plan §7.1, decisions.md D-027).

    RECEIVED -> PROCESSING -> PROPOSED -> PENDING_APPROVAL -> REJECTED
                                                  |
                                                  v
                                              APPROVED -> EXECUTING -> COMPLETED
                                                              |
                                                              v
                                                       EXECUTION_FAILED -> EXECUTING (retry)

Plus two exits the plan's diagram leaves implicit:
- WITHDRAWN: the submitter (or a reviewer who wants to edit it) takes the
  request back before a decision.
- SUPERSEDED: the record changed after it was reviewed, so the review no longer
  describes it. Reachable from every state in which the approval still matters.

Every change of state goes through `advance`, so an impossible step (approving
a rejected request, executing twice) is refused in one place.
"""

from typing import Any

from app.core.errors import ConflictError
from app.models.approvals import ApprovalRequest, ApprovalStatus, Step
from app.models.base import utc_now

S = ApprovalStatus

TRANSITIONS: dict[ApprovalStatus, frozenset[ApprovalStatus]] = {
    S.RECEIVED: frozenset({S.PROCESSING, S.WITHDRAWN}),
    S.PROCESSING: frozenset({S.PROPOSED, S.WITHDRAWN}),
    S.PROPOSED: frozenset({S.PENDING_APPROVAL, S.WITHDRAWN, S.SUPERSEDED}),
    S.PENDING_APPROVAL: frozenset({S.APPROVED, S.REJECTED, S.WITHDRAWN, S.SUPERSEDED}),
    # An approved request is executed straight away; it stays APPROVED only if the
    # process stopped in between, and is then picked up by the execution job.
    S.APPROVED: frozenset({S.EXECUTING, S.SUPERSEDED}),
    # EXECUTING -> EXECUTING: resuming an attempt whose process died (see execution.py).
    S.EXECUTING: frozenset({S.COMPLETED, S.EXECUTION_FAILED, S.SUPERSEDED, S.EXECUTING}),
    S.EXECUTION_FAILED: frozenset({S.EXECUTING, S.SUPERSEDED}),
    # A completed approval is invalidated if the record is reopened (returned to draft).
    S.COMPLETED: frozenset({S.SUPERSEDED}),
    S.REJECTED: frozenset(),
    S.WITHDRAWN: frozenset(),
    S.SUPERSEDED: frozenset(),
}

# Waiting for a person.
OPEN = frozenset({S.RECEIVED, S.PROCESSING, S.PROPOSED, S.PENDING_APPROVAL})
# Approved but not yet applied to the record.
TO_EXECUTE = frozenset({S.APPROVED, S.EXECUTING, S.EXECUTION_FAILED})
# Still says something about the record: superseded when the record changes.
LIVE = OPEN | TO_EXECUTE | {S.COMPLETED}
FINAL = frozenset(s for s, nexts in TRANSITIONS.items() if not nexts)


class InvalidApprovalStep(ConflictError):
    code = "invalid_approval_step"


def _label(status: ApprovalStatus) -> str:
    return status.lower().replace("_", " ")


def advance(current: ApprovalStatus, to: ApprovalStatus) -> ApprovalStatus:
    if to not in TRANSITIONS[current]:
        raise InvalidApprovalStep(
            f"This request is {_label(current)}; it can't become {_label(to)}.",
            details={"status": current, "to": to},
        )
    return to


def step(
    request: ApprovalRequest,
    to: ApprovalStatus,
    actor: str,
    note: str | None = None,
    **changes: Any,
) -> ApprovalRequest:
    """`request` moved to `to`, with the step added to its history. Not saved."""
    entry = Step(at=utc_now(), actor=actor, status=advance(request.status, to), note=note)
    return request.model_copy(
        update={"status": to, "history": [*request.history, entry], **changes}
    )
