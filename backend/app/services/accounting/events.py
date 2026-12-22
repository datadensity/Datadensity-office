"""Queueing an accounting sync. Kept apart (no heavy imports) so the approval
service can ask for one without depending on accounting code."""

import logging
import uuid
from datetime import timedelta

from app.jobs.queue import JobQueue

logger = logging.getLogger(__name__)

ACCOUNTING_SYNC = "accounting_sync"
AFTER_APPROVAL = timedelta(seconds=10)  # let the approval be applied first


async def queue_sync(
    queue: JobQueue | None,
    organization_id: uuid.UUID,
    *,
    delay: timedelta | None = None,
    continuation: bool = False,
) -> None:
    """Never fails the action that asked for it. The job does nothing when no
    accounting software is connected or syncing is off."""
    if queue is None:
        return
    suffix = ":more" if continuation else ""
    try:
        await queue.enqueue(
            ACCOUNTING_SYNC,
            {},
            organization_id=organization_id,
            dedupe_key=f"{ACCOUNTING_SYNC}:{organization_id}{suffix}",
            max_attempts=6,
            delay=delay,
        )
    except Exception:
        logger.warning("could not queue an accounting sync", exc_info=True)
