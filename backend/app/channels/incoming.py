"""What a channel adapter hands the pipeline: one shape for every channel.

It travels as a job payload (JSON), so it is a pydantic model. Attachment
`ref`s are what the channel needs to fetch the file later; nothing is
downloaded until the message is processed.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.messages import Attachment, Source

MAX_CONTENT = 20_000
MAX_ATTACHMENTS = 10


class IncomingMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    channel: Source
    external_id: str  # unique per channel, e.g. "slack:T1:C1:1712.0001"
    sender: str  # email / Slack user id / WhatsApp number (digits)
    sender_name: str = ""
    subject: str = ""
    content: str = Field(default="", max_length=MAX_CONTENT)
    thread_id: str = ""
    received_at: datetime
    attachments: list[Attachment] = Field(default_factory=list, max_length=MAX_ATTACHMENTS)
    # Where an answer goes: Slack {"channel", "thread_ts"}; WhatsApp {"to", "message_id"}.
    reply_to: dict[str, str] = Field(default_factory=dict)
