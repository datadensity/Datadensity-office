"""Messages from communication channels (plan §8.4): one model for Gmail,
Slack and WhatsApp, kept in the Messages tab.

A message is stored once (its `external_id` is the channel's own id), then
processed by one pipeline whatever its channel (services/channels/pipeline.py):
attachments become Documents, and an instruction from a member becomes a draft
that waits for a person in the Inbox.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.base import BaseRecord


class Source(StrEnum):
    GMAIL = "gmail"
    SLACK = "slack"
    WHATSAPP = "whatsapp"


class MessageStatus(StrEnum):
    RECEIVED = "RECEIVED"  # stored, waiting for the pipeline
    PROCESSING = "PROCESSING"
    NEEDS_REVIEW = "NEEDS_REVIEW"  # a draft waits for a person
    DONE = "DONE"  # handled: files filed, question answered, draft confirmed
    IGNORED = "IGNORED"  # nothing for finance, or dismissed by a person
    FAILED = "FAILED"


class SenderKind(StrEnum):
    MEMBER = "member"  # a member of the organisation: instructions are read
    EXTERNAL = "external"  # anyone else: only attachments are filed


class MessageIntent(StrEnum):
    DOCUMENTS = "documents"  # files only
    INSTRUCTION = "instruction"  # a command; a draft was prepared
    QUESTION = "question"  # answered from the records
    UNCLEAR = "unclear"
    NOT_FINANCE = "not_finance"


class Attachment(BaseModel):
    model_config = ConfigDict(frozen=True)

    file_name: str
    mime_type: str = "application/octet-stream"
    size_bytes: int | None = None
    ref: str = ""  # how the channel fetches it (Gmail attachment id, Slack URL, media id)
    document_id: UUID | None = None  # the Document it became
    error: str | None = None  # why it wasn't filed


class Message(BaseRecord):
    """`external_id` is the channel's own id for the message (the dedupe key)."""

    channel: Source
    processing_status: MessageStatus = MessageStatus.RECEIVED
    sender: str  # email address, Slack user id or WhatsApp number
    sender_name: str = ""
    sender_kind: SenderKind = SenderKind.EXTERNAL
    member: str | None = None  # the member's email, when the sender is one
    subject: str = ""
    content: str = ""
    thread_id: str = ""
    received_at: datetime
    attachments: list[Attachment] = Field(default_factory=list)
    attachment_count: int = 0  # kept equal to len(attachments), for the sheet's readers
    intent: MessageIntent | None = None
    summary: str = ""  # one line on what was done
    reply: str = ""  # what Datadensity office answered on the channel
    # A copilot draft (the same shape as the copilot API's) for a person to confirm.
    draft: dict[str, Any] | None = None
    # Channel details to answer in the same conversation.
    reply_to: dict[str, str] = Field(default_factory=dict)
    processing_error: str | None = None
    processed_at: datetime | None = None
    record_entity: str | None = None  # what the confirmed draft became
    record_id: UUID | None = None

    @model_validator(mode="before")
    @classmethod
    def _count(cls, data: Any) -> Any:
        if isinstance(data, dict) and "attachments" in data:
            data = {**data, "attachment_count": len(data["attachments"] or [])}
        return data
