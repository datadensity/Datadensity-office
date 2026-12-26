from datetime import datetime

from pydantic import BaseModel


class MailMemoryOut(BaseModel):
    enabled: bool  # MAIL_MEMORY_ENABLED
    by_meaning: bool  # a Voyage AI key is set
    can_search: bool  # owners and admins
    can_forget: bool  # the owner
    emails: int
    pieces: int
    pieces_with_meaning: int
    documents: int  # emailed documents the reader has read (mail_facts)
    since: datetime | None  # the oldest stored email
