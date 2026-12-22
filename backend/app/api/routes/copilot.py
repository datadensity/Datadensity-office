"""AI finance copilot (plan §6).

POST /organizations/{id}/copilot   {message, history}  -> reply, draft or result

Read-only: a draft is a proposal. It is saved only when the person confirms
it, through the normal customer, vendor, invoice and expense endpoints.
"""

from fastapi import APIRouter

from app.api.deps import CopilotDep
from app.api.schemas.copilot import CopilotIn, CopilotOut
from app.core.rate_limit import RateLimit

router = APIRouter(prefix="/organizations/{organization_id}/copilot", tags=["copilot"])


# Each message is a billed AI call.
@router.post(
    "", response_model=CopilotOut, dependencies=[RateLimit("copilot", per_minute=20, by="user")]
)
async def ask(body: CopilotIn, copilot: CopilotDep) -> CopilotOut:
    return CopilotOut.of(await copilot.ask(body.message, body.history))
