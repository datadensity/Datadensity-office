"""Saved copilot conversations (D-057).

Each person's chats are their own: another member of the organisation, even its
owner, gets "not found". A chat keeps every turn, the copilot's reply with its
draft or table included, so it reads the same when it is opened again; and the
model is shown the words of the last turns, as before.
"""

import json
import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.copilot.understanding import Turn
from app.core.errors import NotFoundError
from app.db.base import as_utc, utc_now
from app.db.models import CopilotChat, CopilotChatMessage

Role = Literal["user", "assistant", "error"]

TITLE_LENGTH = 80
HISTORY_TURNS = 10  # what the model is shown of the conversation so far
LIST_LIMIT = 100
# A question with no reply yet is "being answered" for this long; after that the
# request is taken to have been lost (a restart, a dropped connection).
ANSWER_WAIT = timedelta(minutes=2)


def title_of(message: str) -> str:
    """The first message, on one line and cut at a word (no AI call)."""
    words = " ".join(message.split())
    if len(words) <= TITLE_LENGTH:
        return words
    cut = words[: TITLE_LENGTH - 1].rsplit(" ", 1)[0]
    return cut + "…"


class CopilotChats:
    """One person's chats in one organisation."""

    def __init__(self, db: AsyncSession, organization_id: uuid.UUID, user_id: uuid.UUID) -> None:
        self._db = db
        self._org = organization_id
        self._user = user_id

    async def recent(self, limit: int = LIST_LIMIT) -> Sequence[CopilotChat]:
        rows = await self._db.scalars(
            select(CopilotChat)
            .where(CopilotChat.organization_id == self._org, CopilotChat.user_id == self._user)
            .order_by(CopilotChat.updated_at.desc())
            .limit(limit)
        )
        return rows.all()

    async def get(self, chat_id: uuid.UUID) -> CopilotChat:
        chat = await self._db.get(CopilotChat, chat_id)
        if chat is None or chat.organization_id != self._org or chat.user_id != self._user:
            raise NotFoundError("Chat not found")
        return chat

    async def start(self, first_message: str) -> CopilotChat:
        now = utc_now()
        chat = CopilotChat(
            organization_id=self._org,
            user_id=self._user,
            title=title_of(first_message),
            created_at=now,
            updated_at=now,
        )
        self._db.add(chat)
        await self._db.flush()
        return chat

    async def messages(self, chat: CopilotChat) -> Sequence[CopilotChatMessage]:
        rows = await self._db.scalars(
            select(CopilotChatMessage)
            .where(CopilotChatMessage.chat_id == chat.id)
            .order_by(CopilotChatMessage.position, CopilotChatMessage.created_at)
        )
        return rows.all()

    async def add(
        self, chat: CopilotChat, role: Role, text: str, reply: dict[str, Any] | None = None
    ) -> CopilotChatMessage:
        last = await self._db.scalar(
            select(func.max(CopilotChatMessage.position)).where(
                CopilotChatMessage.chat_id == chat.id
            )
        )
        now = utc_now()
        message = CopilotChatMessage(
            chat_id=chat.id,
            position=(last or 0) + 1,
            role=role,
            text=text,
            reply=json.dumps(reply, ensure_ascii=False) if reply is not None else None,
            created_at=now,
        )
        self._db.add(message)
        chat.updated_at = now
        await self._db.flush()
        return message

    async def history(self, chat: CopilotChat) -> list[Turn]:
        """The words of the last turns: the person's and the copilot's, not errors."""
        turns = [
            Turn(role=m.role, text=m.text[:4000])  # type: ignore[arg-type]
            for m in await self.messages(chat)
            if m.role in ("user", "assistant")
        ]
        return turns[-HISTORY_TURNS:]

    async def remember_saved(
        self, chat_id: uuid.UUID, message_id: uuid.UUID, saved: dict[str, Any]
    ) -> None:
        """What a reply's draft became (so reopening shows the record, not a
        second "Create draft" button)."""
        chat = await self.get(chat_id)
        result = await self._db.execute(
            update(CopilotChatMessage)
            .where(
                CopilotChatMessage.id == message_id,
                CopilotChatMessage.chat_id == chat.id,
                CopilotChatMessage.role == "assistant",
            )
            .values(saved=json.dumps(saved, ensure_ascii=False))
        )
        if result.rowcount == 0:  # type: ignore[attr-defined]
            raise NotFoundError("Message not found")

    async def delete(self, chat_id: uuid.UUID) -> None:
        chat = await self.get(chat_id)
        await self._db.execute(delete(CopilotChat).where(CopilotChat.id == chat.id))


def waiting(messages: Sequence[CopilotChatMessage]) -> bool:
    """The last turn is a question still being answered."""
    if not messages or messages[-1].role != "user":
        return False
    return utc_now() - as_utc(messages[-1].created_at) < ANSWER_WAIT
