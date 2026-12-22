"""Keeping approvals true to their records (plan §7.3).

When a record is returned to draft or cancelled, any approval request still
about it no longer describes what will happen: it is marked SUPERSEDED, with
the reason. Called under the organisation's write lock, after the record write
(the record is the source of truth). If this write fails, the workflow still
refuses the stale request later, because the record's version moved on.
"""

import logging
from uuid import UUID

from app.approvals.workflow import LIVE, step
from app.models.approvals import ApprovalEntity, ApprovalStatus
from app.services.finance.context import FinanceContext

logger = logging.getLogger(__name__)


async def supersede_approvals(
    ctx: FinanceContext, entity: ApprovalEntity, entity_id: UUID, reason: str
) -> None:
    try:
        requests = await ctx.approvals.list(ctx.organization_id)
        for request in requests:
            if request.entity_id != entity_id or request.status not in LIVE:
                continue
            await ctx.approvals.update(
                step(request, ApprovalStatus.SUPERSEDED, ctx.actor, reason, reason=reason),
                expected_version=request.version,
            )
    except Exception:
        logger.warning(
            "could not mark approval requests superseded",
            extra={"entity": entity, "entity_id": str(entity_id)},
            exc_info=True,
        )
