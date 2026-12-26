from datetime import date, datetime

from pydantic import BaseModel

from app.db.models import MemoryImport
from app.services.mail_memory.chats import ImportedChat


class MemoryImportOut(BaseModel):
    source: str  # email | slack | records
    state: str  # running | done | stopped | full | error
    imported: int
    reached: datetime | None  # the oldest item so far
    error: str | None

    @classmethod
    def of(cls, row: MemoryImport) -> "MemoryImportOut":
        return cls(
            source=row.source,
            state=row.state,
            imported=row.imported,
            reached=row.reached,
            error=row.error,
        )


class MailMemoryOut(BaseModel):
    enabled: bool  # MAIL_MEMORY_ENABLED
    by_meaning: bool  # a Voyage AI key is set
    can_search: bool  # owners and admins
    can_forget: bool  # the owner
    emails: int
    slack: int  # messages
    whatsapp: int  # messages, and days of imported chats
    files: int  # documents that didn't come by email
    pieces: int
    pieces_with_meaning: int
    documents: int  # documents whose kind and amount are known (mail_facts)
    since: datetime | None  # the oldest item
    history_years: int  # how far back imports go; 0 = everything
    imports: list[MemoryImportOut]


class ImportedChatOut(BaseModel):
    name: str
    messages: int
    days: int
    first: date
    last: date

    @classmethod
    def of(cls, chat: ImportedChat) -> "ImportedChatOut":
        return cls(**chat.__dict__)
