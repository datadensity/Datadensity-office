"""Feedback from pilot users (plan §12; D-039). Any member may send it.

POST /organizations/{id}/feedback
"""

import uuid

from fastapi import APIRouter, status

from app.api.deps import CurrentUserDep, DbDep
from app.api.schemas.feedback import FeedbackIn, FeedbackOut
from app.core.rate_limit import RateLimit
from app.services.pilot import FeedbackService

router = APIRouter(prefix="/organizations/{organization_id}", tags=["feedback"])


@router.post(
    "/feedback",
    response_model=FeedbackOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[RateLimit("feedback", per_minute=10, by="user")],
)
async def send_feedback(
    organization_id: uuid.UUID, body: FeedbackIn, user: CurrentUserDep, db: DbDep
) -> FeedbackOut:
    entry = await FeedbackService(db).submit(
        user, organization_id, body.kind, body.message, body.page
    )
    return FeedbackOut(id=entry.id, created_at=entry.created_at)
