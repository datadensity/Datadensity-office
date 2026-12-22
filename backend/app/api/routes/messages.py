"""The Inbox: messages from Gmail, Slack and WhatsApp (plan §8.4).

GET  /organizations/{id}/messages                  ?show=inbox|all|ignored
GET  /organizations/{id}/messages/{mid}            message and the documents it brought
POST /organizations/{id}/messages/{mid}/resolve    {version, resolution, record_entity?, record_id?}
POST /organizations/{id}/messages/{mid}/reprocess  {version}  (failed messages)
"""

import uuid

from fastapi import APIRouter

from app.api.deps import MessagesDep
from app.api.schemas.channels import MessageDetailOut, MessageOut, ResolveIn, VersionIn
from app.services.channels.messages import MessageFilter

router = APIRouter(prefix="/organizations/{organization_id}/messages", tags=["messages"])


@router.get("", response_model=list[MessageOut])
async def list_messages(
    messages: MessagesDep, show: MessageFilter = MessageFilter.ALL
) -> list[MessageOut]:
    return [MessageOut.of(m, preview=True) for m in await messages.search(show=show)]


@router.get("/{message_id}", response_model=MessageDetailOut)
async def get_message(message_id: uuid.UUID, messages: MessagesDep) -> MessageDetailOut:
    return MessageDetailOut.of(await messages.get(message_id))


@router.post("/{message_id}/resolve", response_model=MessageDetailOut)
async def resolve(
    message_id: uuid.UUID, body: ResolveIn, messages: MessagesDep
) -> MessageDetailOut:
    await messages.resolve(
        message_id,
        version=body.version,
        resolution=body.resolution,
        record_entity=body.record_entity,
        record_id=body.record_id,
    )
    return MessageDetailOut.of(await messages.get(message_id))


@router.post("/{message_id}/reprocess", response_model=MessageDetailOut)
async def reprocess(
    message_id: uuid.UUID, body: VersionIn, messages: MessagesDep
) -> MessageDetailOut:
    await messages.reprocess(message_id, version=body.version)
    return MessageDetailOut.of(await messages.get(message_id))
