"""Approval notices on Slack and WhatsApp: their words, buttons and the ids the
buttons send back. Pure, so what people see is easy to review and test."""

from typing import Any
from uuid import UUID

from app.models.approvals import ApprovalRequest, ApprovalStatus

APPROVE_ACTION = "approval_approve"
REJECT_ACTION = "approval_reject"
REJECT_VIEW = "approval_reject"
REASON_BLOCK = "reason"
REASON_INPUT = "reason_input"

APPROVE = "approve"
REJECT = "reject"

_OUTCOME = {
    ApprovalStatus.APPROVED: "Approved",
    ApprovalStatus.EXECUTING: "Approved",
    ApprovalStatus.COMPLETED: "Approved and applied",
    ApprovalStatus.EXECUTION_FAILED: "Approved, but applying it failed",
    ApprovalStatus.REJECTED: "Rejected",
    ApprovalStatus.WITHDRAWN: "Withdrawn",
    ApprovalStatus.SUPERSEDED: "No longer applies (the record changed)",
}


def person(actor: str | None) -> str:
    """'user:ada@example.com' -> 'ada@example.com'; system actors keep their name."""
    if not actor:
        return "someone"
    return actor.removeprefix("user:")


def approval_link(frontend_url: str, request_id: UUID) -> str:
    return f"{frontend_url.rstrip('/')}/approvals/{request_id}"


def outcome_line(request: ApprovalRequest) -> str:
    label = _OUTCOME.get(request.status, request.status.value.replace("_", " ").title())
    by = f" by {person(request.decided_by)}" if request.decided_by else ""
    reason = (
        f": {request.reason}"
        if request.reason and request.status == ApprovalStatus.REJECTED
        else ""
    )
    return f"{label}{by}{reason}."


def request_text(request: ApprovalRequest, link: str) -> str:
    return (
        f"Approval needed: {request.summary}\n"
        f"Submitted by {person(request.proposed_by)}. Review it: {link}"
    )


def outcome_text(request: ApprovalRequest, link: str) -> str:
    return f"{request.summary}\n{outcome_line(request)} {link}"


# --- Slack ------------------------------------------------------------------------------


def _section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}


def slack_request_blocks(request: ApprovalRequest, link: str) -> list[dict[str, Any]]:
    value = str(request.id)
    by = f"Submitted by {person(request.proposed_by)}"
    return [
        _section(f"*Approval needed*\n{request.summary}"),
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"{by} · <{link}|Open in Datadensity office>",
                }
            ],
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "action_id": APPROVE_ACTION,
                    "text": {"type": "plain_text", "text": "Approve"},
                    "style": "primary",
                    "value": value,
                },
                {
                    "type": "button",
                    "action_id": REJECT_ACTION,
                    "text": {"type": "plain_text", "text": "Reject"},
                    "style": "danger",
                    "value": value,
                },
            ],
        },
    ]


def slack_outcome_blocks(request: ApprovalRequest, link: str) -> list[dict[str, Any]]:
    return [
        _section(f"*{request.summary}*\n{outcome_line(request)}"),
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"<{link}|Open in Datadensity office>"}],
        },
    ]


def slack_reject_view(private_metadata: str, summary: str) -> dict[str, Any]:
    """The reason dialog. `private_metadata` carries what the submission needs."""
    return {
        "type": "modal",
        "callback_id": REJECT_VIEW,
        "private_metadata": private_metadata,
        "title": {"type": "plain_text", "text": "Reject"},
        "submit": {"type": "plain_text", "text": "Reject"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            _section(summary or "Reject this approval request."),
            {
                "type": "input",
                "block_id": REASON_BLOCK,
                "label": {"type": "plain_text", "text": "Reason"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": REASON_INPUT,
                    "multiline": True,
                    "max_length": 500,
                },
            },
        ],
    }


# --- WhatsApp ---------------------------------------------------------------------------


def button_id(decision: str, request_id: UUID) -> str:
    return f"{decision}:{request_id}"


def parse_button(value: str) -> tuple[str, UUID] | None:
    """'approve:<uuid>' -> ('approve', uuid); None for anything else."""
    decision, _, rest = value.partition(":")
    if decision not in (APPROVE, REJECT):
        return None
    try:
        return decision, UUID(rest)
    except ValueError:
        return None


def whatsapp_buttons(request: ApprovalRequest) -> list[tuple[str, str]]:
    return [(button_id(APPROVE, request.id), "Approve"), (button_id(REJECT, request.id), "Reject")]
