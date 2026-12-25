"""Employee portal sign-in (D-049): employee code + 6-digit PIN.

- A PIN has only a million values, so wrong tries lock the code: 5 in a row
  lock it for 15 minutes, 10 for an hour, every further 5 for a day. The IP
  rate limit on the route adds to that. A right PIN clears the count.
- A wrong code, a wrong PIN, a code without a PIN and a switched-off code all
  get the same answer (and take about as long), so codes can't be probed.
- Sessions are random tokens stored as SHA-256, valid 12 hours, and reach only
  the portal's endpoints (their cookie is scoped to /portal).
- A manager can make a 24-hour PIN reset link; using it sets a new PIN, clears
  the lock and signs out every session of that employee.
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, AuthenticationError, NotFoundError
from app.db.base import as_utc, utc_now
from app.db.models import EmployeeAccess, EmployeeSession
from app.hr import rules
from app.hr.pins import check_pin, hash_pin
from app.services.hr.access import new_token, token_hash

logger = logging.getLogger(__name__)

SESSION_TTL = timedelta(hours=12)
WRONG = "The employee code or PIN is wrong."
LOCKED = "Too many wrong PINs. Try again later, or ask HR for a PIN reset link."
INVALID_RESET = "This link can't be used. Ask HR for a new one."
ACCESS_ENDED = "Your portal access has ended. For documents or questions, contact HR."
# A real hash, so a wrong code costs the same time as a wrong PIN.
_DUMMY_HASH = hash_pin("000000")

Sessions = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class PortalLocked(AppError):
    status_code = 423
    code = "portal_locked"


class InvalidResetLink(NotFoundError):
    code = "invalid_link"


def lock_for(failed_attempts: int) -> timedelta | None:
    """How long the code is locked after this many wrong PINs in a row."""
    if failed_attempts < 5 or failed_attempts % 5:
        return None
    if failed_attempts == 5:
        return timedelta(minutes=15)
    if failed_attempts == 10:
        return timedelta(hours=1)
    return timedelta(days=1)


@dataclass(frozen=True)
class PortalIdentity:
    session_id: uuid.UUID
    access_id: uuid.UUID
    organization_id: uuid.UUID
    employee_id: uuid.UUID
    employee_code: str


@dataclass(frozen=True)
class NewSession:
    token: str
    expires_at: datetime


@dataclass(frozen=True)
class ResetTarget:
    organization_id: uuid.UUID
    employee_id: uuid.UUID
    employee_code: str


def _ended(access: EmployeeAccess, now: datetime) -> bool:
    """Past the end of portal access after an exit (D-050)."""
    return access.access_ends_at is not None and as_utc(access.access_ends_at) <= now


class PortalAuth:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def sign_in(self, code: str, pin: str, *, user_agent: str | None) -> NewSession:
        now = utc_now()
        async with self._sessions() as db:
            access = await db.scalar(
                select(EmployeeAccess).where(
                    EmployeeAccess.employee_code == rules.normalize_code(code)
                )
            )
            usable = access is not None and access.active and access.pin_hash is not None
            if access is not None and access.locked_until and access.locked_until > now:
                raise PortalLocked(LOCKED)
            right = check_pin(pin, access.pin_hash if usable and access else _DUMMY_HASH)
            if not (usable and right and access):
                if access is not None and usable:
                    access.failed_attempts += 1
                    lock = lock_for(access.failed_attempts)
                    if lock:
                        access.locked_until = now + lock
                        logger.warning(
                            "portal code locked",
                            extra={"organization_id": str(access.organization_id)},
                        )
                    await db.commit()
                raise AuthenticationError(WRONG)
            access.failed_attempts = 0
            access.locked_until = None
            if _ended(access, now):
                # Told only after the right PIN, so it reveals nothing to a guesser.
                await db.commit()
                raise AuthenticationError(ACCESS_ENDED)
            token = new_token()
            expires = now + SESSION_TTL
            db.add(
                EmployeeSession(
                    token_hash=token_hash(token),
                    access_id=access.id,
                    expires_at=expires,
                    user_agent=(user_agent or "")[:512] or None,
                )
            )
            await db.commit()
            return NewSession(token, expires)

    async def identify(self, token: str | None) -> PortalIdentity:
        """The signed-in employee, or 401."""
        if not token:
            raise AuthenticationError("Sign in to the employee portal.")
        async with self._sessions() as db:
            row = (
                await db.execute(
                    select(EmployeeSession, EmployeeAccess)
                    .join(EmployeeAccess, EmployeeAccess.id == EmployeeSession.access_id)
                    .where(EmployeeSession.token_hash == token_hash(token))
                )
            ).first()
        if row is None:
            raise AuthenticationError("Sign in to the employee portal.")
        session, access = row
        now = utc_now()
        if session.expires_at <= now or not access.active or access.pin_hash is None:
            raise AuthenticationError("Your session has ended. Sign in again.")
        if _ended(access, now):
            raise AuthenticationError(ACCESS_ENDED)
        return PortalIdentity(
            session_id=session.id,
            access_id=access.id,
            organization_id=access.organization_id,
            employee_id=access.employee_id,
            employee_code=access.employee_code,
        )

    async def sign_out(self, token: str | None) -> None:
        if not token:
            return
        async with self._sessions() as db:
            await db.execute(
                delete(EmployeeSession).where(EmployeeSession.token_hash == token_hash(token))
            )
            await db.commit()

    async def change_pin(self, who: PortalIdentity, current: str, new: str) -> None:
        """Needs the current PIN; signs out the employee's other sessions."""
        async with self._sessions() as db:
            access = await db.get(EmployeeAccess, who.access_id)
            if access is None or not check_pin(current, access.pin_hash):
                raise AuthenticationError("Your current PIN is wrong.")
            access.pin_hash = hash_pin(new)
            await db.execute(
                delete(EmployeeSession).where(
                    EmployeeSession.access_id == access.id, EmployeeSession.id != who.session_id
                )
            )
            await db.commit()

    # --- PIN reset links ----------------------------------------------------------------

    async def reset_target(self, token: str) -> ResetTarget:
        async with self._sessions() as db:
            access = await self._reset_access(db, token)
            return ResetTarget(access.organization_id, access.employee_id, access.employee_code)

    async def reset_pin(self, token: str, pin: str) -> str:
        """Sets the new PIN; returns the employee code."""
        async with self._sessions() as db:
            access = await self._reset_access(db, token)
            access.pin_hash = hash_pin(pin)
            access.pin_reset_token_hash = None
            access.pin_reset_expires_at = None
            access.failed_attempts = 0
            access.locked_until = None
            await db.execute(delete(EmployeeSession).where(EmployeeSession.access_id == access.id))
            await db.commit()
            logger.info("portal PIN reset", extra={"organization_id": str(access.organization_id)})
            return access.employee_code

    @staticmethod
    async def _reset_access(db: AsyncSession, token: str) -> EmployeeAccess:
        access = await db.scalar(
            select(EmployeeAccess).where(EmployeeAccess.pin_reset_token_hash == token_hash(token))
        )
        if (
            access is None
            or not access.active
            or access.pin_reset_expires_at is None
            or access.pin_reset_expires_at <= utc_now()
            or _ended(access, utc_now())
        ):
            raise InvalidResetLink(INVALID_RESET)
        return access
