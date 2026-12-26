"""AI finance copilot (plan §6) and each person's saved chats (D-057).

POST   /organizations/{id}/copilot              {message, chat_id?} -> reply, draft or result
GET    /organizations/{id}/copilot/chats        the caller's chats, newest first
GET    /organizations/{id}/copilot/chats/{chat}            one chat with its turns
DELETE /organizations/{id}/copilot/chats/{chat}
PUT    /organizations/{id}/copilot/chats/{chat}/messages/{message}/saved
       what a reply's draft became, so the chat shows the record when reopened

Read-only: a draft is a proposal. It is saved only when the person confirms
it, through the normal customer, vendor, invoice and expense endpoints.
Chats are private: only the person who had the conversation can open it.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import CopilotDep, CurrentUserDep, DbDep
from app.api.schemas.copilot import (
    ChatMessageOut,
    ChatOut,
    ChatSummaryOut,
    CopilotIn,
    CopilotOut,
    SavedIn,
)
from app.core.errors import AppError
from app.core.rate_limit import RateLimit
from app.services.copilot_chats import CopilotChats, waiting

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/organizations/{organization_id}/copilot", tags=["copilot"])


def get_chats(organization_id: uuid.UUID, user: CurrentUserDep, db: DbDep) -> CopilotChats:
    # Membership is checked by the router-level organisation guard.
    return CopilotChats(db, organization_id, user.id)


ChatsDep = Annotated[CopilotChats, Depends(get_chats)]


# Each message is a billed AI call.
@router.post(
    "", response_model=CopilotOut, dependencies=[RateLimit("copilot", per_minute=20, by="user")]
)
async def ask(body: CopilotIn, copilot: CopilotDep, chats: ChatsDep, db: DbDep) -> CopilotOut:
    if body.chat_id:
        chat = await chats.get(body.chat_id)
        history = await chats.history(chat)
    else:
        chat = await chats.start(body.message)
        history = body.history
    chat_id = chat.id
    await chats.add(chat, "user", body.message)
    # Kept before the AI call: leaving the page doesn't lose the question, and a
    # reopened chat shows it being answered.
    await db.commit()
    try:
        reply = CopilotOut.of(await copilot.ask(body.message, history))
    except Exception as exc:
        code, text = (
            (exc.code, exc.message) if isinstance(exc, AppError) else ("internal_error", "")
        )
        try:
            await db.rollback()
            chat = await chats.get(chat_id)
            await chats.add(chat, "error", text or "Something went wrong.", {"code": code})
            await db.commit()
        except Exception:  # the reply's own error matters more
            logger.exception("copilot chat: could not keep the error")
        if isinstance(exc, AppError):  # so the page can show the chat it started
            exc.details.setdefault("chat_id", str(chat_id))
        raise
    answer = await chats.add(chat, "assistant", reply.reply, reply.model_dump(mode="json"))
    return reply.model_copy(update={"chat_id": chat.id, "message_id": answer.id})


@router.get("/chats", response_model=list[ChatSummaryOut])
async def list_chats(chats: ChatsDep) -> list[ChatSummaryOut]:
    return [ChatSummaryOut.of(c) for c in await chats.recent()]


@router.get("/chats/{chat_id}", response_model=ChatOut)
async def get_chat(chat_id: uuid.UUID, chats: ChatsDep) -> ChatOut:
    chat = await chats.get(chat_id)
    messages = await chats.messages(chat)
    return ChatOut(
        **ChatSummaryOut.of(chat).model_dump(),
        messages=[ChatMessageOut.of(m) for m in messages],
        waiting=waiting(messages),
    )


@router.delete("/chats/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat(chat_id: uuid.UUID, chats: ChatsDep) -> Response:
    await chats.delete(chat_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/chats/{chat_id}/messages/{message_id}/saved", status_code=status.HTTP_204_NO_CONTENT)
async def remember_saved(
    chat_id: uuid.UUID, message_id: uuid.UUID, body: SavedIn, chats: ChatsDep
) -> Response:
    await chats.remember_saved(chat_id, message_id, body.saved.model_dump(mode="json"))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
