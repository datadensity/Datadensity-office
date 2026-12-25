"""Employees for owners and admins (D-048): add, view, correct, new links,
welcome emails, files, exits (D-050) and the HR settings. Members can't use
any of it."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
    PermissionDeniedError,
)
from app.db.base import utc_now
from app.db.models import EmployeeAccess, Organization, User
from app.documents.files import sniff_mime_type
from app.hr import exits, id_card, invite_email, joining_letter, relieving_letter, rules
from app.hr.profile import HrProfile, hr_profile, policies_version
from app.integrations.google_api import (
    GoogleApi,
    GoogleApiError,
    GoogleReauthRequired,
    GoogleTransientError,
)
from app.jobs.queue import JobQueue
from app.models.employees import Employee, EmployeeStatus, ExitReason, WelcomeStatus
from app.services.finance.context import FinanceContext
from app.services.hr.access import LINK_TTL, join_url, new_token, pin_reset_url, token_hash
from app.services.hr.documents import (
    MAX_PHOTO_BYTES,
    card_details,
    legal_name,
    letter_details,
    relieving_details,
    signatory,
)
from app.services.hr.files import FIELD, EmployeeFiles, FileKind
from app.services.hr.inputs import EmployeeCreate, EmployeeUpdate, ExitInput
from app.services.hr.mail import NO_SEND, CantSend, gmail_sender

logger = logging.getLogger(__name__)

EMPLOYEE_WELCOME = "employee_welcome"
EMPLOYEE_RELIEVING = "employee_relieving"
MAX_FILE_BYTES = 10 * 1024 * 1024


def welcome_job_key(employee_id: uuid.UUID) -> str:
    return f"employee-welcome:{employee_id}"


@dataclass(frozen=True)
class EmployeeView:
    employee: Employee
    link_expires_at: datetime | None  # an unused onboarding link, while it is valid
    link_expired: bool  # INVITED and the last link ran out (or there is none)
    portal_ready: bool  # a PIN is set and access is on
    portal_locked_until: datetime | None = None  # too many wrong PINs (D-049)
    portal_access_ends_at: datetime | None = None  # after an exit (D-050)


@dataclass(frozen=True)
class NewLink:
    url: str
    expires_at: datetime
    emailed_to: str | None = None  # the onboarding link went to this address (D-053)
    email_error: str | None = None  # why it didn't; the link is still there to copy


@dataclass(frozen=True)
class HrSettings:
    profile: HrProfile
    policies: str  # what new employees see (the default template if none saved)
    policies_version: str
    uses_default_policies: bool
    signatory_name: str
    signatory_title: str


async def queue_welcome(queue: JobQueue, organization_id: uuid.UUID, employee_id: uuid.UUID):
    await queue.enqueue(
        EMPLOYEE_WELCOME,
        {"employee_id": str(employee_id)},
        organization_id=organization_id,
        dedupe_key=welcome_job_key(employee_id),
    )


async def queue_relieving(
    queue: JobQueue,
    organization_id: uuid.UUID,
    employee_id: uuid.UUID,
    last_working_day,
    *,
    delay: timedelta | None = None,
) -> None:
    """The relieving job for this last working day. A changed day queues another;
    the old one then finds a different day and does nothing."""
    await queue.enqueue(
        EMPLOYEE_RELIEVING,
        {"employee_id": str(employee_id), "last_working_day": last_working_day.isoformat()},
        organization_id=organization_id,
        dedupe_key=f"employee-relieving:{employee_id}:{last_working_day.isoformat()}",
        delay=delay if delay and delay > timedelta(0) else None,
    )


class EmployeeService:
    def __init__(
        self,
        ctx: FinanceContext,
        db: AsyncSession,
        org: Organization,
        files: EmployeeFiles | None,
        queue: JobQueue,
        *,
        frontend_url: str,
        user_id: uuid.UUID | None,
        api: Callable[[uuid.UUID], GoogleApi] | None = None,
    ) -> None:
        self._api = api
        self._ctx = ctx
        self._db = db
        self._org = org
        self._files = files
        self._queue = queue
        self._frontend = frontend_url
        self._user_id = user_id

    # --- Reading ----------------------------------------------------------------------

    async def list(self) -> list[EmployeeView]:
        self._require_manager()
        employees = await self._ctx.employees.list(self._org.id)
        access = await self._access_by_employee()
        views = [self._view(e, access.get(e.id)) for e in employees]
        return sorted(views, key=lambda v: v.employee.employee_code)

    async def get(self, employee_id: uuid.UUID) -> EmployeeView:
        self._require_manager()
        employee = await self._ctx.employees.get(self._org.id, employee_id)
        return self._view(employee, await self._access(employee_id))

    # --- Changes ----------------------------------------------------------------------

    async def create(
        self, data: EmployeeCreate, *, idempotency_key: str | None = None
    ) -> tuple[EmployeeView, NewLink]:
        self._require_manager()
        async with self._ctx.lock(self._org.id):
            if idempotency_key and (
                done := await self._ctx.employees.existing(self._org.id, idempotency_key)
            ):
                # The first response (with the link) was lost: a fresh link replaces it.
                link = await self._issue_link(done)
                view = self._view(done, await self._access(done.id))
            else:
                view, link = await self._add(data, idempotency_key)
        # Outside the lock: sending takes a moment and must not hold up other writes.
        return view, await self._email_link(view.employee, link)

    async def _add(
        self, data: EmployeeCreate, idempotency_key: str | None
    ) -> tuple[EmployeeView, NewLink]:
        """Adds the employee (under the lock) and makes the first link."""
        prefix = await self._prefix()
        codes = [e.employee_code for e in await self._ctx.employees.list(self._org.id)]
        codes += list(
            await self._db.scalars(
                select(EmployeeAccess.employee_code).where(
                    EmployeeAccess.organization_id == self._org.id
                )
            )
        )
        employee = Employee(
            organization_id=self._org.id,
            employee_code=rules.employee_code(prefix, codes),
            name=data.name,
            designation=data.designation,
            department=data.department,
            joining_date=data.joining_date,
            monthly_gross=data.monthly_gross,
            email=data.email,
            source="manual",
        )
        # The sheet row first, then the link (database). Database writes held
        # open across the sheet write would block its idempotency key on SQLite.
        # If the link isn't saved, "New link" on the employee page makes one.
        saved = await self._ctx.employees.create(employee, idempotency_key=idempotency_key)
        link = await self._issue_link(saved)
        logger.info(
            "employee added",
            extra={"organization_id": str(self._org.id), "employee_id": str(saved.id)},
        )
        return self._view(saved, await self._access(saved.id)), link

    async def update(
        self, employee_id: uuid.UUID, data: EmployeeUpdate, *, version: int
    ) -> EmployeeView:
        self._require_manager()
        if data.date_of_birth:
            try:
                rules.date_of_birth(data.date_of_birth, self._ctx.today())
            except ValueError as exc:
                raise DomainValidationError(
                    str(exc), details={"fields": {"date_of_birth": str(exc)}}
                ) from None
        async with self._ctx.lock(self._org.id):
            current = await self._ctx.employees.get(self._org.id, employee_id)
            if current.version != version:
                raise ConflictError(
                    "Someone changed this employee since you opened it. Reload and try again.",
                    details={"current_version": current.version},
                )
            changed = current.model_copy(update=data.model_dump())
            saved = await self._ctx.employees.update(changed, expected_version=version)
        return self._view(saved, await self._access(employee_id))

    async def new_link(self, employee_id: uuid.UUID) -> NewLink:
        """A fresh 24-hour onboarding link; the previous one stops working."""
        self._require_manager()
        employee = await self._ctx.employees.get(self._org.id, employee_id)
        if employee.status != EmployeeStatus.INVITED:
            raise DomainValidationError("This employee has already completed onboarding.")
        return await self._email_link(employee, await self._issue_link(employee))

    async def pin_reset_link(self, employee_id: uuid.UUID) -> NewLink:
        """A 24-hour link where the employee sets a new portal PIN (D-049). It also
        unlocks a code locked by wrong PINs; the previous reset link stops working."""
        self._require_manager()
        employee = await self._ctx.employees.get(self._org.id, employee_id)
        access = await self._access(employee_id)
        if employee.status == EmployeeStatus.INVITED or access is None or not access.active:
            raise DomainValidationError("A PIN can be reset once the employee has onboarded.")
        if access.access_ends_at and access.access_ends_at <= utc_now():
            raise DomainValidationError("Their portal access has ended.")
        token = new_token()
        expires = utc_now() + LINK_TTL
        access.pin_reset_token_hash = token_hash(token)
        access.pin_reset_expires_at = expires
        await self._db.flush()
        return NewLink(url=pin_reset_url(self._frontend, token), expires_at=expires)

    async def resend_welcome(self, employee_id: uuid.UUID) -> EmployeeView:
        self._require_manager()
        async with self._ctx.lock(self._org.id):
            current = await self._ctx.employees.get(self._org.id, employee_id)
            if current.status != EmployeeStatus.ACTIVE or not current.email:
                raise DomainValidationError(
                    "The welcome email goes out once the employee has completed onboarding."
                )
            saved = await self._ctx.employees.update(
                current.model_copy(
                    update={"welcome_status": WelcomeStatus.PENDING, "welcome_error": None}
                ),
                expected_version=current.version,
            )
        await queue_welcome(self._queue, self._org.id, employee_id)
        return self._view(saved, await self._access(employee_id))

    # --- Exits (D-050) -----------------------------------------------------------------

    async def record_exit(self, employee_id: uuid.UUID, data: ExitInput) -> EmployeeView:
        """Records (or changes) the last working day. The relieving job runs that
        day at 18:00, local time; until then the employee is "leaving"."""
        self._require_manager()
        today = self._ctx.today()
        resigned_on = data.resignation_date if data.reason == ExitReason.RESIGNED else None
        async with self._ctx.lock(self._org.id):
            current = await self._ctx.employees.get(self._org.id, employee_id)
            self._check_version(current, data.version)
            if current.status == EmployeeStatus.EXITED:
                raise DomainValidationError("This employee has already left.")
            if current.status != EmployeeStatus.ACTIVE:
                raise DomainValidationError(
                    "Only an employee who has completed onboarding can be offboarded."
                )
            problems = exits.exit_problems(
                last_day=data.last_working_day,
                resignation_date=resigned_on,
                joined_on=current.joining_date,
                today=today,
            )
            if problems:
                raise DomainValidationError(
                    "Some details need attention: " + "; ".join(problems.values()),
                    details={"fields": problems},
                )
            saved = await self._ctx.employees.update(
                current.model_copy(
                    update={
                        "exit_reason": data.reason,
                        "resignation_date": resigned_on,
                        "last_working_day": data.last_working_day,
                        "exit_note": data.note,
                        "exit_recorded_at": utc_now(),
                        "relieving_status": None,
                        "relieving_error": None,
                    }
                ),
                expected_version=data.version,
            )
        # The job first: the queue writes in its own session, which an open write
        # in ours would block on SQLite. Then the database after the sheet (see create).
        when = exits.relieving_time(data.last_working_day, self._org.timezone)
        await queue_relieving(
            self._queue, self._org.id, employee_id, data.last_working_day, delay=when - utc_now()
        )
        access = await self._access(employee_id)
        if access is not None:
            access.access_ends_at = exits.access_ends_at(data.last_working_day, self._org.timezone)
            await self._db.flush()
        logger.info(
            "employee exit recorded",
            extra={"organization_id": str(self._org.id), "employee_id": str(employee_id)},
        )
        return self._view(saved, access)

    async def cancel_exit(self, employee_id: uuid.UUID, *, version: int) -> EmployeeView:
        """Only while they are still leaving: once the relieving job has run, they have left."""
        self._require_manager()
        async with self._ctx.lock(self._org.id):
            current = await self._ctx.employees.get(self._org.id, employee_id)
            self._check_version(current, version)
            if current.status != EmployeeStatus.ACTIVE or current.last_working_day is None:
                raise DomainValidationError("There is no exit in progress to cancel.")
            saved = await self._ctx.employees.update(
                current.model_copy(
                    update={
                        "exit_reason": None,
                        "resignation_date": None,
                        "last_working_day": None,
                        "exit_note": None,
                        "exit_recorded_at": None,
                    }
                ),
                expected_version=version,
            )
        access = await self._access(employee_id)
        if access is not None:
            access.access_ends_at = None
            await self._db.flush()
        return self._view(saved, access)

    async def resend_relieving(self, employee_id: uuid.UUID) -> EmployeeView:
        self._require_manager()
        async with self._ctx.lock(self._org.id):
            current = await self._ctx.employees.get(self._org.id, employee_id)
            if current.status != EmployeeStatus.EXITED or current.last_working_day is None:
                raise DomainValidationError(
                    "The relieving letter goes out on the last working day."
                )
            saved = await self._ctx.employees.update(
                current.model_copy(
                    update={"relieving_status": WelcomeStatus.PENDING, "relieving_error": None}
                ),
                expected_version=current.version,
            )
        await queue_relieving(self._queue, self._org.id, employee_id, current.last_working_day)
        return self._view(saved, await self._access(employee_id))

    async def relieving_letter(self, employee_id: uuid.UUID) -> bytes:
        self._require_manager()
        employee = await self._ctx.employees.get(self._org.id, employee_id)
        if employee.exit_reason is None or employee.last_working_day is None:
            raise DomainValidationError("Record the exit first.")
        return relieving_letter.render(
            relieving_details(self._org, employee, await self._owner_name())
        )

    # --- Files ------------------------------------------------------------------------

    async def file(self, employee_id: uuid.UUID, kind: FileKind) -> tuple[bytes, str]:
        """An uploaded document (photo, Aadhaar, PAN); (content, mime type)."""
        self._require_manager()
        employee = await self._ctx.employees.get(self._org.id, employee_id)
        file_id = getattr(employee, FIELD[kind])
        if not file_id or self._files is None:
            raise NotFoundError("No such file for this employee.")
        content = await self._files.get(file_id, max_bytes=MAX_FILE_BYTES)
        return content, sniff_mime_type(content) or "application/octet-stream"

    async def id_card(self, employee_id: uuid.UUID) -> bytes:
        self._require_manager()
        employee = await self._ctx.employees.get(self._org.id, employee_id)
        photo = await self._photo(employee)
        return id_card.render(card_details(self._org, employee), photo)

    async def joining_letter(self, employee_id: uuid.UUID) -> bytes:
        self._require_manager()
        employee = await self._ctx.employees.get(self._org.id, employee_id)
        if employee.status == EmployeeStatus.INVITED:
            raise DomainValidationError("The joining letter is ready once onboarding is complete.")
        issued = (employee.onboarded_at or utc_now()).date()
        details = letter_details(self._org, employee, await self._owner_name(), issued_on=issued)
        return joining_letter.render(details)

    async def _photo(self, employee: Employee) -> bytes | None:
        if not employee.photo_file_id or self._files is None:
            return None
        return await self._files.get(employee.photo_file_id, max_bytes=MAX_PHOTO_BYTES)

    # --- HR settings ------------------------------------------------------------------

    async def settings(self) -> HrSettings:
        self._require_manager()
        return await hr_settings(self._db, self._org)

    async def save_settings(self, profile: HrProfile) -> HrSettings:
        self._require_manager()
        self._org.hr_profile = profile.model_dump_json(exclude_none=True)
        await self._db.flush()
        return await hr_settings(self._db, self._org)

    # --- Helpers ----------------------------------------------------------------------

    @staticmethod
    def _check_version(current: Employee, version: int) -> None:
        if current.version != version:
            raise ConflictError(
                "Someone changed this employee since you opened it. Reload and try again.",
                details={"current_version": current.version},
            )

    def _require_manager(self) -> None:
        if not self._ctx.is_manager:
            raise PermissionDeniedError("Only owners and admins can see and manage employees.")

    async def _prefix(self) -> str:
        if self._org.employee_prefix:
            return self._org.employee_prefix
        taken = set(
            await self._db.scalars(
                select(Organization.employee_prefix).where(
                    Organization.employee_prefix.is_not(None)
                )
            )
        )
        prefix = rules.employee_prefix(self._org.name, taken)
        self._org.employee_prefix = prefix
        try:
            await self._db.commit()  # settled now, whatever happens next
        except IntegrityError:
            await self._db.rollback()
            raise ConflictError("Two organisations picked the same code. Try again.") from None
        return prefix

    async def _access(self, employee_id: uuid.UUID) -> EmployeeAccess | None:
        return await self._db.scalar(
            select(EmployeeAccess).where(
                EmployeeAccess.organization_id == self._org.id,
                EmployeeAccess.employee_id == employee_id,
            )
        )

    async def _access_by_employee(self) -> dict[uuid.UUID, EmployeeAccess]:
        rows = await self._db.scalars(
            select(EmployeeAccess).where(EmployeeAccess.organization_id == self._org.id)
        )
        return {a.employee_id: a for a in rows}

    async def _issue_link(self, employee: Employee) -> NewLink:
        token = new_token()
        expires = utc_now() + LINK_TTL
        access = await self._access(employee.id)
        if access is None:
            access = EmployeeAccess(
                organization_id=self._org.id,
                employee_id=employee.id,
                employee_code=employee.employee_code,
                created_by_user_id=self._user_id,
            )
            self._db.add(access)
        access.invite_token_hash = token_hash(token)
        access.invite_expires_at = expires
        access.invite_used_at = None
        await self._db.flush()
        return NewLink(url=join_url(self._frontend, token), expires_at=expires)

    async def _email_link(self, employee: Employee, link: NewLink) -> NewLink:
        """Emails the onboarding link to the employee's address from the connected
        Gmail (D-053). A failure never loses the link: it is returned to copy and
        send by hand, with the reason."""
        if not employee.email or self._api is None:
            return link
        # The link must exist before anyone can open it from their inbox.
        await self._db.commit()
        try:
            gmail, sender = await gmail_sender(self._db, self._org.id, self._api)
            sign = signatory(
                hr_profile(self._org.hr_profile), await self._owner_name(), legal_name(self._org)
            )
            local = link.expires_at.astimezone(ZoneInfo(self._org.timezone))
            message = invite_email.build(
                invite_email.Invite(
                    organization=legal_name(self._org),
                    sender_email=sender,
                    employee_name=employee.name,
                    employee_email=employee.email,
                    designation=employee.designation,
                    url=link.url,
                    expires=invite_email.expires_text(local),
                    signatory_name=sign.name,
                    signatory_title=sign.title,
                )
            )
            await gmail.send(message.as_bytes())
        except CantSend as exc:
            return replace(link, email_error=_no_resend(str(exc)))
        except GoogleReauthRequired:
            return replace(link, email_error=_no_resend(NO_SEND))
        except GoogleTransientError:
            return replace(link, email_error="Google didn't respond.")
        except GoogleApiError as exc:
            return replace(link, email_error=f"Gmail refused the email: {exc.message}")
        logger.info(
            "onboarding link emailed",
            extra={"organization_id": str(self._org.id), "employee_id": str(employee.id)},
        )
        return replace(link, emailed_to=employee.email)

    async def _owner_name(self) -> str | None:
        owner = await self._db.get(User, self._org.owner_user_id)
        return owner.name if owner else None

    @staticmethod
    def _view(e: Employee, access: EmployeeAccess | None) -> EmployeeView:
        now = utc_now()
        live = (
            access is not None
            and e.status == EmployeeStatus.INVITED
            and access.invite_token_hash is not None
            and access.invite_used_at is None
            and access.invite_expires_at is not None
            and access.invite_expires_at > now
        )
        return EmployeeView(
            employee=e,
            link_expires_at=access.invite_expires_at if live and access else None,
            link_expired=e.status == EmployeeStatus.INVITED and not live,
            portal_ready=bool(access and access.pin_hash and access.active),
            portal_locked_until=access.locked_until
            if access and access.locked_until and access.locked_until > now
            else None,
            portal_access_ends_at=access.access_ends_at if access else None,
        )


async def hr_settings(db: AsyncSession, org: Organization) -> HrSettings:
    profile = hr_profile(org.hr_profile)
    owner = await db.get(User, org.owner_user_id)
    sign = signatory(profile, owner.name if owner else None, legal_name(org))
    text = profile.policies_text
    return HrSettings(
        profile=profile,
        policies=text,
        policies_version=policies_version(text),
        uses_default_policies=profile.policies is None,
        signatory_name=sign.name,
        signatory_title=sign.title,
    )


def _no_resend(message: str) -> str:
    """The mail messages end with "then press Resend", which fits the welcome
    email; here the link is on screen to copy instead."""
    return message.removesuffix(", then press Resend.").removesuffix(" then press Resend.") + "."
