"""The welcome job (D-048): draws the E-ID card and the joining letter, files
both in the employee's Drive folder, and emails them from the organisation's
connected Gmail.

The employee is already onboarded when this runs, so a failure here never
undoes anything: the employee page shows what went wrong (welcome_error) and
a manager can resend. Only a temporary Google failure is retried.
"""

import logging
import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.db.base import utc_now
from app.db.models import Channel, ChannelConnection, ConnectionStatus, GoogleCredential, User
from app.hr import id_card, joining_letter
from app.hr.profile import hr_profile
from app.hr.welcome_email import Welcome, build
from app.integrations.gmail import GMAIL_SEND_SCOPE, GmailClient
from app.integrations.google_api import (
    GoogleApi,
    GoogleApiError,
    GoogleReauthRequired,
    GoogleTransientError,
)
from app.jobs.queue import ClaimedJob
from app.jobs.worker import JobError
from app.models.employees import Employee, EmployeeStatus, WelcomeStatus
from app.services.hr.documents import (
    MAX_PHOTO_BYTES,
    card_details,
    legal_name,
    letter_details,
    signatory,
)
from app.services.hr.files import FileKind
from app.services.hr.handle import HrHandle, HrUnavailable, OpenHr

logger = logging.getLogger(__name__)

HR_ACTOR = "system:hr"
NO_GMAIL = "Connect Gmail in Integrations so LedgerPilot can send emails, then press Resend."
NO_SEND = "Reconnect Gmail in Integrations to allow sending emails, then press Resend."


class _CantSend(Exception):
    pass


class EmployeeWelcomeJob:
    def __init__(self, open_hr: OpenHr, google_api: Callable[[uuid.UUID], GoogleApi]) -> None:
        self._open_hr = open_hr
        self._api = google_api

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("No organisation.", retryable=False)
        employee_id = uuid.UUID(job.payload["employee_id"])
        try:
            async with self._open_hr(job.organization_id, HR_ACTOR) as h:
                await self._run(h, employee_id, last_attempt=job.attempts >= job.max_attempts)
        except HrUnavailable as exc:
            raise JobError(
                "The organisation's spreadsheet or Drive is not ready.", retryable=False
            ) from exc

    async def _run(self, h: HrHandle, employee_id: uuid.UUID, *, last_attempt: bool) -> None:
        try:
            employee = await h.ctx.employees.get(h.org.id, employee_id)
        except NotFoundError:
            return
        if employee.status != EmployeeStatus.ACTIVE or not employee.email:
            return

        try:
            employee, card, letter = await self._file_documents(h, employee)
            gmail, sender = await self._sender(h.db, h.org.id)
            owner = await h.db.get(User, h.org.owner_user_id)
            sign = signatory(
                hr_profile(h.org.hr_profile), owner.name if owner else None, legal_name(h.org)
            )
            message = build(
                Welcome(
                    organization=legal_name(h.org),
                    sender_email=sender,
                    employee_name=employee.name,
                    employee_email=employee.email,
                    designation=employee.designation,
                    department=employee.department,
                    employee_code=employee.employee_code,
                    joining_date=employee.joining_date,
                    signatory_name=sign.name,
                    signatory_title=sign.title,
                    portal_url=None,  # the employee portal arrives in H2
                ),
                id_card_png=card,
                joining_letter_pdf=letter,
            )
            await gmail.send(message.as_bytes())
        except _CantSend as exc:
            await self._record(h, employee_id, WelcomeStatus.FAILED, str(exc))
            return
        except GoogleTransientError as exc:
            if last_attempt:
                await self._record(
                    h, employee_id, WelcomeStatus.FAILED, "Google didn't respond. Press Resend."
                )
                return
            raise JobError("Google is unavailable; trying again.", retryable=True) from exc
        except GoogleReauthRequired:
            await self._record(h, employee_id, WelcomeStatus.FAILED, NO_SEND)
            return
        except GoogleApiError as exc:
            await self._record(
                h, employee_id, WelcomeStatus.FAILED, f"Gmail refused the email: {exc.message}"
            )
            return
        await self._record(h, employee_id, WelcomeStatus.SENT, None)
        logger.info(
            "welcome email sent",
            extra={"organization_id": str(h.org.id), "employee_id": str(employee_id)},
        )

    async def _documents(self, h: HrHandle, e: Employee) -> tuple[bytes, bytes]:
        photo = (
            await h.files.get(e.photo_file_id, max_bytes=MAX_PHOTO_BYTES)
            if e.photo_file_id
            else None
        )
        card = id_card.render(card_details(h.org, e), photo)
        owner = await h.db.get(User, h.org.owner_user_id)
        issued = (e.onboarded_at or utc_now()).date()
        letter = joining_letter.render(
            letter_details(h.org, e, owner.name if owner else None, issued_on=issued)
        )
        return card, letter

    async def _file_documents(self, h: HrHandle, e: Employee) -> tuple[Employee, bytes, bytes]:
        """Save (or refresh) the card and letter in the employee's folder."""
        card, letter = await self._documents(h, e)
        folder = e.drive_folder_id or await h.files.folder(e)
        safe = e.employee_code
        card_id = await h.files.put(
            e.id,
            folder,
            FileKind.ID_CARD,
            f"E-ID {safe}.png",
            "image/png",
            card,
            replace=e.id_card_file_id,
        )
        letter_id = await h.files.put(
            e.id,
            folder,
            FileKind.JOINING_LETTER,
            f"Joining letter {safe}.pdf",
            "application/pdf",
            letter,
            replace=e.joining_letter_file_id,
        )
        if (card_id, letter_id, folder) == (
            e.id_card_file_id,
            e.joining_letter_file_id,
            e.drive_folder_id,
        ):
            return e, card, letter
        async with h.ctx.lock(h.org.id):
            current = await h.ctx.employees.get(h.org.id, e.id)
            saved = await h.ctx.employees.update(
                current.model_copy(
                    update={
                        "id_card_file_id": card_id,
                        "joining_letter_file_id": letter_id,
                        "drive_folder_id": folder,
                    }
                ),
                expected_version=current.version,
            )
        return saved, card, letter

    async def _sender(
        self, db: AsyncSession, organization_id: uuid.UUID
    ) -> tuple[GmailClient, str]:
        connection = await db.scalar(
            select(ChannelConnection).where(
                ChannelConnection.organization_id == organization_id,
                ChannelConnection.channel == Channel.GMAIL,
            )
        )
        if (
            connection is None
            or connection.status != ConnectionStatus.ACTIVE
            or connection.connected_by_user_id is None
        ):
            raise _CantSend(NO_GMAIL)
        credential = await db.get(GoogleCredential, connection.connected_by_user_id)
        if credential is None or GMAIL_SEND_SCOPE not in credential.scopes.split():
            raise _CantSend(NO_SEND)
        return GmailClient(self._api(connection.connected_by_user_id)), connection.external_account

    async def _record(
        self, h: HrHandle, employee_id: uuid.UUID, status: WelcomeStatus, error: str | None
    ) -> None:
        async with h.ctx.lock(h.org.id):
            current = await h.ctx.employees.get(h.org.id, employee_id)
            await h.ctx.employees.update(
                current.model_copy(
                    update={
                        "welcome_status": status,
                        "welcome_error": error,
                        "welcome_sent_at": utc_now()
                        if status == WelcomeStatus.SENT
                        else current.welcome_sent_at,
                    }
                ),
                expected_version=current.version,
            )
