"""Request and response bodies for channel connections and the Inbox."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from app.api.schemas.copilot import DraftOut
from app.api.schemas.documents import DocumentOut
from app.db.models import Channel, ChannelIdentity
from app.models.messages import (
    Attachment,
    Message,
    MessageIntent,
    MessageStatus,
    SenderKind,
    Source,
)
from app.services.channels.messages import MessageDetail, Resolution
from app.services.channels.setup import ChannelsOverview, ConnectionView

PREVIEW = 280

# --- Connections --------------------------------------------------------------------------


class AvailabilityOut(BaseModel):
    gmail: bool
    slack: bool
    whatsapp: bool


class ConnectionOut(BaseModel):
    channel: Channel
    status: str
    account: str
    display_name: str
    connected_by: str | None
    connected_by_me: bool
    connected_at: datetime
    last_sync_at: datetime | None
    last_error: str | None
    settings: dict[str, str]

    @classmethod
    def of(cls, v: ConnectionView) -> "ConnectionOut":
        return cls(**v.__dict__)


class IdentityOut(BaseModel):
    channel: Channel
    address: str
    linked_at: datetime

    @classmethod
    def of(cls, i: ChannelIdentity) -> "IdentityOut":
        return cls(channel=Channel(i.channel), address=i.address, linked_at=i.created_at)


class ChannelsOut(BaseModel):
    available: AvailabilityOut
    connections: list[ConnectionOut]
    mine: list[IdentityOut]
    can_manage: bool
    webhooks: dict[str, str]

    @classmethod
    def of(cls, o: ChannelsOverview) -> "ChannelsOut":
        return cls(
            available=AvailabilityOut(**o.available.__dict__),
            connections=[ConnectionOut.of(c) for c in o.connections],
            mine=[IdentityOut.of(i) for i in o.mine],
            can_manage=o.can_manage,
            webhooks=o.webhooks if o.can_manage else {},
        )


class WhatsAppConnectIn(BaseModel):
    phone_number_id: Annotated[str, Field(min_length=1, max_length=40)]
    # Leave out to keep the stored token (changing only the template).
    access_token: Annotated[str | None, Field(max_length=1000)] = None
    template_name: Annotated[str | None, Field(max_length=512)] = None
    template_language: Annotated[str | None, Field(max_length=15)] = None


class WhatsAppNumberIn(BaseModel):
    number: Annotated[str, Field(min_length=6, max_length=32)]


# --- Messages -----------------------------------------------------------------------------


class AttachmentOut(BaseModel):
    file_name: str
    mime_type: str
    size_bytes: int | None
    document_id: UUID | None
    error: str | None

    @classmethod
    def of(cls, a: Attachment) -> "AttachmentOut":
        return cls(
            file_name=a.file_name,
            mime_type=a.mime_type,
            size_bytes=a.size_bytes,
            document_id=a.document_id,
            error=a.error,
        )


class MessageOut(BaseModel):
    id: UUID
    version: int
    channel: Source
    processing_status: MessageStatus
    sender: str
    sender_name: str
    sender_kind: SenderKind
    member: str | None
    subject: str
    content: str
    received_at: datetime
    attachments: list[AttachmentOut]
    intent: MessageIntent | None
    summary: str
    reply: str
    draft: DraftOut | None
    processing_error: str | None
    processed_at: datetime | None
    record_entity: str | None
    record_id: UUID | None

    @classmethod
    def of(cls, m: Message, *, preview: bool = False) -> "MessageOut":
        content = m.content
        if preview and len(content) > PREVIEW:
            content = content[:PREVIEW].rstrip() + "…"
        return cls(
            id=m.id,
            version=m.version,
            channel=m.channel,
            processing_status=m.processing_status,
            sender=m.sender,
            sender_name=m.sender_name,
            sender_kind=m.sender_kind,
            member=m.member,
            subject=m.subject,
            content=content,
            received_at=m.received_at,
            attachments=[AttachmentOut.of(a) for a in m.attachments],
            intent=m.intent,
            summary=m.summary,
            reply=m.reply,
            draft=DraftOut.model_validate(m.draft) if m.draft else None,
            processing_error=m.processing_error,
            processed_at=m.processed_at,
            record_entity=m.record_entity,
            record_id=m.record_id,
        )


class MessageDetailOut(BaseModel):
    message: MessageOut
    documents: list[DocumentOut]

    @classmethod
    def of(cls, d: MessageDetail) -> "MessageDetailOut":
        return cls(
            message=MessageOut.of(d.message),
            documents=[DocumentOut.of(doc) for doc in d.documents],
        )


class ResolveIn(BaseModel):
    version: int
    resolution: Resolution
    record_entity: Annotated[str | None, Field(pattern="^(invoice|expense|customer|vendor)$")] = (
        None
    )
    record_id: UUID | None = None


class VersionIn(BaseModel):
    version: int
