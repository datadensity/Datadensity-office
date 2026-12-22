"""Login sessions.

The client holds a random token in an HTTP-only cookie; the database holds only
its SHA-256 hash, so a database leak does not leak usable sessions. Sessions are
server-side, so signing out (or deleting a user) takes effect immediately.

A session ends at its absolute expiry (SESSION_TTL_DAYS) or after
SESSION_IDLE_HOURS without use, whichever comes first. `last_seen_at` is
written at most every few minutes, so ordinary reads stay read-only. That write
is committed at once: an open write would hold SQLite's single write lock for the
whole request, and stores that commit on their own connection (idempotency keys)
would then wait for it and fail with "database is locked".
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security import hash_token, new_token
from app.db.base import utc_now
from app.db.models import User, UserSession

TOUCH_EVERY = timedelta(minutes=5)


class SessionService:
    def __init__(
        self, db: AsyncSession, ttl: timedelta, idle: timedelta = timedelta(hours=72)
    ) -> None:
        self._db = db
        self._ttl = ttl
        self._idle = idle

    async def create(self, user: User, user_agent: str | None = None) -> str:
        token = new_token()
        now = utc_now()
        self._db.add(
            UserSession(
                token_hash=hash_token(token),
                user_id=user.id,
                expires_at=now + self._ttl,
                last_seen_at=now,
                user_agent=(user_agent or "")[:512] or None,
            )
        )
        user.last_seen_at = now
        await self._db.flush()
        return token

    async def current(self, token: str) -> UserSession | None:
        """The live session for this token, refreshed; None if it ended."""
        session = await self._db.scalar(
            select(UserSession).where(
                UserSession.token_hash == hash_token(token),
                UserSession.expires_at > utc_now(),
            )
        )
        if session is None:
            return None
        now = utc_now()
        seen = session.last_seen_at or session.created_at
        if now - seen > self._idle:
            await self._db.delete(session)
            await self._db.commit()
            return None
        if now - seen > TOUCH_EVERY:
            session.last_seen_at = now
            session.user.last_seen_at = now  # outlives the session (pilot report)
            await self._db.commit()
        return session

    async def resolve(self, token: str) -> User | None:
        session = await self.current(token)
        return session.user if session else None

    async def list_for(self, user: User) -> list[UserSession]:
        rows = await self._db.scalars(
            select(UserSession)
            .where(UserSession.user_id == user.id, UserSession.expires_at > utc_now())
            .order_by(UserSession.created_at.desc())
        )
        cutoff = utc_now() - self._idle
        return [s for s in rows if (s.last_seen_at or s.created_at) > cutoff]

    async def revoke(self, token: str) -> None:
        await self._db.execute(
            delete(UserSession).where(UserSession.token_hash == hash_token(token))
        )

    async def revoke_one(self, user: User, session_id: uuid.UUID) -> None:
        """Sign out one of this user's sessions (e.g. a lost laptop)."""
        result = await self._db.execute(
            delete(UserSession).where(UserSession.id == session_id, UserSession.user_id == user.id)
        )
        if not result.rowcount:  # type: ignore[attr-defined]
            raise NotFoundError("Session not found")

    async def revoke_others(self, user: User, keep_token: str) -> int:
        """Sign out everywhere except this browser."""
        result = await self._db.execute(
            delete(UserSession).where(
                UserSession.user_id == user.id,
                UserSession.token_hash != hash_token(keep_token),
            )
        )
        return result.rowcount or 0  # type: ignore[attr-defined]

    async def purge_expired(self, now: datetime | None = None) -> int:
        """Housekeeping: sessions past their expiry or idle limit."""
        now = now or utc_now()
        idle_cutoff = now - self._idle
        result = await self._db.execute(
            delete(UserSession).where(
                or_(
                    UserSession.expires_at <= now,
                    UserSession.last_seen_at <= idle_cutoff,
                    (UserSession.last_seen_at.is_(None)) & (UserSession.created_at <= idle_cutoff),
                )
            )
        )
        return result.rowcount or 0  # type: ignore[attr-defined]
