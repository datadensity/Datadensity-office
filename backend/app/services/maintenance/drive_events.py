"""Queueing a Drive folder pass (D-044). Kept apart (no heavy imports) so
requests and other jobs can ask for one cheaply."""

import logging
import uuid
from datetime import timedelta

from app.jobs.queue import JobQueue

logger = logging.getLogger(__name__)

ARRANGE_DRIVE = "arrange_drive"
# Lets a burst of changes (upload, read, link, approve) settle into one pass.
SETTLE = timedelta(seconds=20)


async def queue_arrange(
    queue: JobQueue | None, organization_id: uuid.UUID | None, *, settle: bool = True
) -> None:
    """Never fails the action that asked for it."""
    if queue is None or organization_id is None:
        return
    try:
        await queue.enqueue(
            ARRANGE_DRIVE,
            {"organization_id": str(organization_id)},
            organization_id=organization_id,
            dedupe_key=f"{ARRANGE_DRIVE}:{organization_id}",
            max_attempts=3,
            delay=SETTLE if settle else None,
        )
    except Exception:
        logger.warning("could not queue a drive folder pass", exc_info=True)
