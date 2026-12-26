"""WhatsApp in the company memory (D-058): messages to the business number as they
come, and whole chats from WhatsApp's own export file.

WhatsApp gives a business app only the messages sent to its number. Other chats
(personal, groups) and old messages can't be read by any app; the export file is
how they get in.
"""

import asyncio
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.incoming import IncomingMessage
from app.channels.rules import clean_slack_text
from app.integrations.file_text import file_text, readable
from app.jobs.queue import JobQueue
from app.mail_memory.whatsapp_export import ExportedChat, parse_export
from app.models.messages import Message, Source
from app.services.mail_memory.imports import queue_embedding
from app.services.mail_memory.store import MailStore, NewMail, item_key

logger = logging.getLogger(__name__)

REMEMBER_CHAT = "remember_chat"
SUBJECT = 120  # characters of a chat message shown as its title


def headline(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= SUBJECT else line[: SUBJECT - 1] + "…"


def message_item(m: Message | IncomingMessage) -> NewMail:
    """A WhatsApp message, or a Slack one the app has only its own copy of."""
    slack = m.channel == Source.SLACK
    text = clean_slack_text(m.content) if slack else m.content
    names = [a.file_name for a in m.attachments]
    who = m.sender_name or (m.sender if slack else f"+{m.sender}")
    place = "Message to the app" if slack else who
    body = text + (f"\nFiles: {', '.join(names)}" if names else "")
    return NewMail(
        mailbox="",
        gmail_id=item_key(m.external_id),
        thread_id=m.thread_id[:64],
        sender=m.sender,
        sender_name=who,
        subject=headline(text or ", ".join(names)),
        received_at=m.received_at,
        attachment_names=names,
        pieces=[("message", f"{who}, {m.received_at:%Y-%m-%d}: {body}")],
        source=m.channel.value,
        place=place,
    )


async def queue_whatsapp(
    queue: JobQueue, organization_id: uuid.UUID, incoming: IncomingMessage
) -> None:
    await queue.enqueue(
        REMEMBER_CHAT,
        {"source": "whatsapp", "message": incoming.model_dump(mode="json")},
        organization_id=organization_id,
        dedupe_key=f"{REMEMBER_CHAT}:{incoming.external_id}"[:255],
        max_attempts=5,
    )


@dataclass(frozen=True)
class ImportedChat:
    name: str
    messages: int
    days: int
    first: date
    last: date


class WhatsAppExports:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], queue: JobQueue) -> None:
        self._sessions = sessions
        self._queue = queue

    async def add(
        self, org_id: uuid.UUID, content: bytes, file_name: str, name: str = ""
    ) -> ImportedChat:
        """Store the chat, a day per item. The same chat exported again later adds
        the new days and updates changed ones. Raises NotAChat."""
        chat = await asyncio.to_thread(parse_export, content, file_name, readable)
        title = name.strip() or chat.name
        items = await asyncio.to_thread(_items, chat, title)
        async with self._sessions() as db:
            store = MailStore(db)
            same = set()
            for start in range(0, len(items), 500):
                batch = {i.gmail_id: i.thread_id for i in items[start : start + 500]}
                stored = await store.known(org_id, list(batch))
                same |= {k for k, row in stored.items() if row.thread_id == batch[k]}
            changed = [i for i in items if i.gmail_id not in same]
            for start in range(0, len(changed), 200):
                await store.replace_all(org_id, changed[start : start + 200])
        await queue_embedding(self._queue, org_id)
        logger.info("whatsapp chat imported", extra={"days": len(items), "changed": len(changed)})
        return ImportedChat(
            title, chat.messages, len(chat.days), chat.days[0].day, chat.days[-1].day
        )


def _items(chat: ExportedChat, title: str) -> list[NewMail]:
    texts = {n: t for n, c in chat.files.items() if (t := file_text(c, n)).strip()}
    items = []
    for day in chat.days:
        text = day.text
        files = {n: t for n, t in texts.items() if n in text}
        head = f"WhatsApp chat {title}, {day.day.isoformat()}\n"
        items.append(
            NewMail(
                mailbox="",
                gmail_id=item_key(  # long enough to be hashed whatever the title
                    f"whatsapp:export:{title.casefold()}:{day.day}".ljust(70)
                ),
                # What the day held, to tell an unchanged day when imported again.
                thread_id=hashlib.sha256(text.encode()).hexdigest(),
                sender=", ".join(day.people)[:320],
                sender_name=", ".join(day.people)[:255],
                subject=f"{title}, {day.day:%d %b %Y}",
                received_at=datetime.combine(day.day, time(12), UTC),
                attachment_names=list(files),
                pieces=[("chat", head + text), *files.items()],
                source="whatsapp",
                place=title,
            )
        )
    return items
