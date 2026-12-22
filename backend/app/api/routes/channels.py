"""Channel connections (plan §8) and members' own addresses.

GET    /organizations/{id}/channels                connections, availability, my addresses
POST   /organizations/{id}/channels/gmail/sync     fetch new mail now
PUT    /organizations/{id}/channels/whatsapp       connect / update the business number
DELETE /organizations/{id}/channels/{channel}      disconnect (GMAIL | SLACK | WHATSAPP)
PUT    /organizations/{id}/channels/me/whatsapp    link my WhatsApp number
DELETE /organizations/{id}/channels/me/{channel}   unlink my address

Gmail and Slack are connected by browser redirects (routes/integrations.py).
"""

import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import ChannelSetupDep, CurrentUserDep
from app.api.schemas.channels import (
    ChannelsOut,
    ConnectionOut,
    IdentityOut,
    WhatsAppConnectIn,
    WhatsAppNumberIn,
)
from app.db.models import Channel

router = APIRouter(prefix="/organizations/{organization_id}/channels", tags=["channels"])


@router.get("", response_model=ChannelsOut)
async def overview(
    organization_id: uuid.UUID, user: CurrentUserDep, setup: ChannelSetupDep
) -> ChannelsOut:
    return ChannelsOut.of(await setup.overview(user, organization_id))


@router.post("/gmail/sync", status_code=status.HTTP_202_ACCEPTED)
async def sync_gmail(
    organization_id: uuid.UUID, user: CurrentUserDep, setup: ChannelSetupDep
) -> dict[str, str]:
    await setup.sync_gmail(user, organization_id)
    return {"status": "queued"}


@router.put("/whatsapp", response_model=ConnectionOut)
async def connect_whatsapp(
    organization_id: uuid.UUID,
    body: WhatsAppConnectIn,
    user: CurrentUserDep,
    setup: ChannelSetupDep,
) -> ConnectionOut:
    view = await setup.connect_whatsapp(
        user,
        organization_id,
        phone_number_id=body.phone_number_id,
        access_token=body.access_token,
        template_name=body.template_name,
        template_language=body.template_language,
    )
    return ConnectionOut.of(view)


@router.put("/me/whatsapp", response_model=IdentityOut)
async def link_whatsapp(
    organization_id: uuid.UUID,
    body: WhatsAppNumberIn,
    user: CurrentUserDep,
    setup: ChannelSetupDep,
) -> IdentityOut:
    return IdentityOut.of(await setup.link_whatsapp(user, organization_id, body.number))


@router.delete("/me/{channel}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink(
    organization_id: uuid.UUID, channel: Channel, user: CurrentUserDep, setup: ChannelSetupDep
) -> Response:
    await setup.unlink(user, organization_id, channel)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{channel}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(
    organization_id: uuid.UUID, channel: Channel, user: CurrentUserDep, setup: ChannelSetupDep
) -> Response:
    await setup.disconnect(user, organization_id, channel)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
