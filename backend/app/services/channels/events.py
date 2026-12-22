"""Approval events that channels announce. Kept apart (no heavy imports) so the
approval service can raise them without depending on channel code."""

import logging
from enum import StrEnum
from uuid import UUID

from app.jobs.queue import JobQueue

logger = logging.getLogger(__name__)

NOTIFY_APPROVAL = "notify_approval"


class ApprovalEvent(StrEnum):
    SUBMITTED = "submitted"  # ask the approvers
    DECIDED = "decided"  # update the asks, tell the submitter


async def announce(
    queue: JobQueue | None, organization_id: UUID, request_id: UUID, event: ApprovalEvent
) -> None:
    """Queue the notices. Never fails the action that raised the event."""
    if queue is None:
        return
    try:
        await queue.enqueue(
            NOTIFY_APPROVAL,
            {"request_id": str(request_id), "event": event.value},
            organization_id=organization_id,
            dedupe_key=f"{NOTIFY_APPROVAL}:{request_id}:{event.value}",
            max_attempts=4,
        )
    except Exception:
        logger.warning("could not queue approval notices", exc_info=True)
