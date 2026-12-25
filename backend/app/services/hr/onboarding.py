"""The public onboarding form behind /join/<token> (D-048).

No one is signed in here: the link itself is the credential, so it is checked
on every call, and an invalid, used or expired link gets the same answer.
Submitting claims the link first (one atomic update), so two submissions can't
both succeed; if anything after that fails, the claim and the uploads are undone
and the employee can submit again.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.db.base import utc_now
from app.db.models import EmployeeAccess
from app.documents.files import PDF, check_upload
from app.hr import id_card, rules
from app.hr.pins import hash_pin
from app.jobs.queue import JobQueue
from app.models.employees import Employee, EmployeeStatus, WelcomeStatus
from app.services.hr.access import token_hash
from app.services.hr.documents import MAX_PHOTO_BYTES, legal_name
from app.services.hr.employees import hr_settings, queue_welcome
from app.services.hr.files import FIELD, FileKind
from app.services.hr.handle import HrHandle, HrUnavailable, OpenHr
from app.services.hr.inputs import OnboardingForm

logger = logging.getLogger(__name__)

INVALID_LINK = "This link is invalid or has expired. Ask your employer for a new one."
REQUIRED_FILES = (FileKind.PHOTO, FileKind.AADHAAR_FRONT, FileKind.PAN)
UPLOAD_KINDS = (*REQUIRED_FILES, FileKind.AADHAAR_BACK)
# Four files of at most 5 MB each, plus the form fields.
ONBOARDING_UPLOAD_BYTES = len(UPLOAD_KINDS) * MAX_PHOTO_BYTES + 256 * 1024


class InvalidLink(NotFoundError):
    code = "invalid_link"


@dataclass(frozen=True)
class Upload:
    content: bytes
    file_name: str | None


@dataclass(frozen=True)
class OnboardingInfo:
    organization: str
    name: str
    designation: str
    department: str | None
    joining_date: date | None
    expires_at: datetime
    policies: str
    policies_version: str
    email: str | None = None  # entered by the manager; the form starts with it (D-053)


@dataclass(frozen=True)
class Onboarded:
    employee_code: str
    email: str


@dataclass(frozen=True)
class _Claim:
    access_id: uuid.UUID
    organization_id: uuid.UUID
    employee_id: uuid.UUID


class OnboardingService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        open_hr: OpenHr,
        queue: JobQueue,
    ) -> None:
        self._sessions = sessions
        self._open_hr = open_hr
        self._queue = queue

    async def lookup(self, token: str) -> OnboardingInfo:
        async with self._sessions() as db:
            access = await db.scalar(
                select(EmployeeAccess).where(EmployeeAccess.invite_token_hash == token_hash(token))
            )
            if access is None or not _live(access):
                raise InvalidLink(INVALID_LINK)
            expires_at = access.invite_expires_at
            org_id, employee_id = access.organization_id, access.employee_id
        assert expires_at is not None
        try:
            async with self._open_hr(org_id, "system:onboarding") as h:
                employee = await _invited(h, employee_id)
                settings = await hr_settings(h.db, h.org)
                return OnboardingInfo(
                    organization=legal_name(h.org),
                    name=employee.name,
                    designation=employee.designation,
                    department=employee.department,
                    joining_date=employee.joining_date,
                    expires_at=expires_at,
                    policies=settings.policies,
                    policies_version=settings.policies_version,
                    email=employee.email,
                )
        except HrUnavailable:
            raise InvalidLink(INVALID_LINK) from None

    async def submit(
        self, token: str, form: OnboardingForm, uploads: dict[FileKind, Upload]
    ) -> Onboarded:
        checked = _check_files(uploads)  # before claiming: a bad file costs nothing
        claim = await self._claim(token)
        uploaded: list[str] = []
        pin_saved = False
        try:
            async with self._open_hr(claim.organization_id, "system:onboarding") as h:
                settings = await hr_settings(h.db, h.org)
                if form.policies_version != settings.policies_version:
                    raise ConflictError(
                        "The company updated its policies while you were filling in the form. "
                        "Read them again and accept to continue.",
                        details={"policies_version": settings.policies_version},
                    )
                try:
                    rules.date_of_birth(form.date_of_birth, h.ctx.today())
                except ValueError as exc:
                    raise DomainValidationError(
                        str(exc), details={"fields": {"date_of_birth": str(exc)}}
                    ) from None
                employee = await _invited(h, claim.employee_id)

                folder = await h.files.folder(employee)
                file_ids: dict[str, str] = {}
                for kind, (name, mime, content) in checked.items():
                    file_id = await h.files.put(employee.id, folder, kind, name, mime, content)
                    uploaded.append(file_id)
                    file_ids[FIELD[kind]] = file_id

                # The PIN first (database), the record last (sheet): if the sheet
                # write fails, the PIN is taken back with the claim below.
                access = await h.db.get(EmployeeAccess, claim.access_id)
                assert access is not None
                access.pin_hash = hash_pin(form.pin)
                access.failed_attempts = 0
                access.locked_until = None
                await h.db.commit()
                pin_saved = True

                now = utc_now()
                async with h.ctx.lock(h.org.id):
                    current = await h.ctx.employees.get(h.org.id, employee.id)
                    if current.status != EmployeeStatus.INVITED:
                        raise InvalidLink(INVALID_LINK)
                    done = current.model_copy(
                        update={
                            **file_ids,
                            "status": EmployeeStatus.ACTIVE,
                            "email": form.email,
                            "phone": form.phone,
                            "date_of_birth": form.date_of_birth,
                            "gender": form.gender,
                            "blood_group": form.blood_group,
                            "father_or_spouse_name": form.father_or_spouse_name,
                            "current_address": form.current_address,
                            "permanent_address": form.permanent_address or form.current_address,
                            "emergency_contact_name": form.emergency_contact_name,
                            "emergency_contact_relation": form.emergency_contact_relation,
                            "emergency_contact_phone": form.emergency_contact_phone,
                            "pan": form.pan,
                            "aadhaar_last4": form.aadhaar_number,  # already cut to 4 digits
                            "bank_account_name": form.bank_account_name,
                            "bank_account_number": form.bank_account_number,
                            "bank_ifsc": form.bank_ifsc,
                            "drive_folder_id": folder,
                            "onboarded_at": now,
                            "consent_at": now,
                            "policies_accepted_at": now,
                            "policies_version": settings.policies_version,
                            "welcome_status": WelcomeStatus.PENDING,
                            "welcome_error": None,
                        }
                    )
                    await h.ctx.employees.update(done, expected_version=current.version)
                # The link is spent for good.
                access.invite_token_hash = None
                await h.db.commit()
        except HrUnavailable:
            await self._release(claim, clear_pin=pin_saved)
            raise InvalidLink(INVALID_LINK) from None
        except BaseException:
            await self._release(claim, clear_pin=pin_saved)
            await self._discard(claim.organization_id, uploaded)
            raise

        await queue_welcome(self._queue, claim.organization_id, claim.employee_id)
        logger.info(
            "employee onboarded",
            extra={"organization_id": str(claim.organization_id), "employee_id": str(employee.id)},
        )
        return Onboarded(employee_code=employee.employee_code, email=form.email)

    async def _claim(self, token: str) -> _Claim:
        now = utc_now()
        async with self._sessions() as db:
            row = (
                await db.execute(
                    update(EmployeeAccess)
                    .where(
                        EmployeeAccess.invite_token_hash == token_hash(token),
                        EmployeeAccess.invite_used_at.is_(None),
                        EmployeeAccess.invite_expires_at > now,
                        EmployeeAccess.active.is_(True),
                    )
                    .values(invite_used_at=now)
                    .returning(
                        EmployeeAccess.id,
                        EmployeeAccess.organization_id,
                        EmployeeAccess.employee_id,
                    )
                )
            ).first()
            await db.commit()
        if row is None:
            raise InvalidLink(INVALID_LINK)
        return _Claim(row[0], row[1], row[2])

    async def _release(self, claim: _Claim, *, clear_pin: bool) -> None:
        """Give the link back after a failed submission, so it can be tried again."""
        try:
            async with self._sessions() as db:
                values: dict[str, object] = {"invite_used_at": None}
                if clear_pin:
                    values["pin_hash"] = None
                await db.execute(
                    update(EmployeeAccess)
                    .where(
                        EmployeeAccess.id == claim.access_id,
                        EmployeeAccess.invite_token_hash.is_not(None),
                    )
                    .values(**values)
                )
                await db.commit()
        except Exception:
            logger.exception("could not release an onboarding link")

    async def _discard(self, organization_id: uuid.UUID, file_ids: list[str]) -> None:
        if not file_ids:
            return
        try:
            async with self._open_hr(organization_id, "system:onboarding") as h:
                for file_id in file_ids:
                    await h.files.discard(file_id)
        except Exception:
            logger.warning("could not discard onboarding uploads")


def _live(access: EmployeeAccess) -> bool:
    return (
        access.active
        and access.invite_used_at is None
        and access.invite_expires_at is not None
        and access.invite_expires_at > utc_now()
    )


async def _invited(h: HrHandle, employee_id: uuid.UUID) -> Employee:
    try:
        employee = await h.ctx.employees.get(h.org.id, employee_id)
    except NotFoundError:
        raise InvalidLink(INVALID_LINK) from None
    if employee.status != EmployeeStatus.INVITED:
        raise InvalidLink(INVALID_LINK)
    return employee


def _check_files(uploads: dict[FileKind, Upload]) -> dict[FileKind, tuple[str, str, bytes]]:
    """(name, mime type, content) per kind. The photo must be an image the card can use."""
    errors: dict[str, str] = {}
    out: dict[FileKind, tuple[str, str, bytes]] = {}
    for kind in UPLOAD_KINDS:
        upload = uploads.get(kind)
        if upload is None or not upload.content:
            if kind in REQUIRED_FILES:
                errors[kind.value] = "Required"
            continue
        try:
            f = check_upload(upload.content, upload.file_name, max_bytes=MAX_PHOTO_BYTES)
            if kind == FileKind.PHOTO:
                if f.mime_type == PDF:
                    raise DomainValidationError("The photo must be a JPEG or PNG image.")
                id_card.check_photo(f.content)
        except DomainValidationError as exc:
            errors[kind.value] = exc.message
            continue
        except id_card.UnreadablePhoto as exc:
            errors[kind.value] = str(exc)
            continue
        out[kind] = (f"{kind.value}-{f.file_name}", f.mime_type, f.content)
    if errors:
        raise DomainValidationError(
            "Some files need attention: " + "; ".join(f"{k}: {v}" for k, v in errors.items()),
            details={"fields": errors},
        )
    return out
