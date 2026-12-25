"""The relieving job (D-050). Queued for 18:00 on the last working day, local
time. It marks the employee EXITED, files the relieving letter in their Drive
folder and emails it from the organisation's Gmail.

A job whose day no longer matches the employee's (the exit was changed or
cancelled) does nothing. Leaving never depends on the email: a failure to
send is shown on the employee page with a Resend button. Only a temporary
Google failure is retried.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import date

from app.core.errors import NotFoundError
from app.db.base import utc_now
from app.db.models import User
from app.hr import exits, relieving_letter
from app.hr.profile import hr_profile
from app.hr.relieving_email import Relieving, build
from app.integrations.google_api import (
    GoogleApi,
    GoogleApiError,
    GoogleReauthRequired,
    GoogleTransientError,
)
from app.jobs.queue import ClaimedJob
from app.jobs.worker import JobError
from app.models.employees import Employee, EmployeeStatus, WelcomeStatus
from app.services.hr.access import portal_url
from app.services.hr.documents import legal_name, relieving_details, signatory
from app.services.hr.files import FileKind
from app.services.hr.handle import HrHandle, HrUnavailable, OpenHr
from app.services.hr.mail import NO_SEND, CantSend, gmail_sender

logger = logging.getLogger(__name__)

HR_ACTOR = "system:hr"


class EmployeeRelievingJob:
    def __init__(
        self,
        open_hr: OpenHr,
        google_api: Callable[[uuid.UUID], GoogleApi],
        *,
        frontend_url: str,
    ) -> None:
        self._open_hr = open_hr
        self._api = google_api
        self._frontend = frontend_url

    async def __call__(self, job: ClaimedJob) -> None:
        if job.organization_id is None:
            raise JobError("No organisation.", retryable=False)
        employee_id = uuid.UUID(job.payload["employee_id"])
        day = date.fromisoformat(job.payload["last_working_day"])
        try:
            async with self._open_hr(job.organization_id, HR_ACTOR) as h:
                await self._run(h, employee_id, day, last_attempt=job.attempts >= job.max_attempts)
        except HrUnavailable as exc:
            raise JobError(
                "The organisation's spreadsheet or Drive is not ready.", retryable=False
            ) from exc

    async def _run(
        self, h: HrHandle, employee_id: uuid.UUID, day: date, *, last_attempt: bool
    ) -> None:
        try:
            employee = await h.ctx.employees.get(h.org.id, employee_id)
        except NotFoundError:
            return
        if (
            employee.status == EmployeeStatus.INVITED
            or employee.exit_reason is None
            or employee.last_working_day != day
        ):
            return  # cancelled or moved: the job for the new day does the work
        if utc_now() < exits.relieving_time(day, h.org.timezone):
            raise JobError("Too early for the relieving letter.", retryable=True)
        employee = await self._mark_exited(h, employee)

        try:
            employee, letter = await self._file_letter(h, employee)
            if not employee.email:
                await self._record(h, employee_id, WelcomeStatus.FAILED, "No email address.")
                return
            gmail, sender = await gmail_sender(h.db, h.org.id, self._api)
            owner = await h.db.get(User, h.org.owner_user_id)
            sign = signatory(
                hr_profile(h.org.hr_profile), owner.name if owner else None, legal_name(h.org)
            )
            message = build(
                Relieving(
                    organization=legal_name(h.org),
                    sender_email=sender,
                    employee_name=employee.name,
                    employee_email=employee.email,
                    employee_code=employee.employee_code,
                    last_working_day=day,
                    portal_until=exits.portal_last_day(day),
                    portal_url=portal_url(self._frontend),
                    signatory_name=sign.name,
                    signatory_title=sign.title,
                ),
                letter_pdf=letter,
            )
            await gmail.send(message.as_bytes())
        except CantSend as exc:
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
                h, employee_id, WelcomeStatus.FAILED, f"Google refused it: {exc.message}"
            )
            return
        await self._record(h, employee_id, WelcomeStatus.SENT, None)
        logger.info(
            "relieving letter sent",
            extra={"organization_id": str(h.org.id), "employee_id": str(employee_id)},
        )

    async def _mark_exited(self, h: HrHandle, e: Employee) -> Employee:
        if e.status == EmployeeStatus.EXITED:
            return e
        async with h.ctx.lock(h.org.id):
            current = await h.ctx.employees.get(h.org.id, e.id)
            if current.status == EmployeeStatus.EXITED:
                return current
            saved = await h.ctx.employees.update(
                current.model_copy(
                    update={"status": EmployeeStatus.EXITED, "exited_at": utc_now()}
                ),
                expected_version=current.version,
            )
        logger.info(
            "employee exited", extra={"organization_id": str(h.org.id), "employee_id": str(e.id)}
        )
        return saved

    async def _file_letter(self, h: HrHandle, e: Employee) -> tuple[Employee, bytes]:
        owner = await h.db.get(User, h.org.owner_user_id)
        letter = relieving_letter.render(relieving_details(h.org, e, owner.name if owner else None))
        folder = e.drive_folder_id or await h.files.folder(e)
        file_id = await h.files.put(
            e.id,
            folder,
            FileKind.RELIEVING_LETTER,
            f"Relieving letter {e.employee_code}.pdf",
            "application/pdf",
            letter,
            replace=e.relieving_letter_file_id,
        )
        if (file_id, folder) == (e.relieving_letter_file_id, e.drive_folder_id):
            return e, letter
        async with h.ctx.lock(h.org.id):
            current = await h.ctx.employees.get(h.org.id, e.id)
            saved = await h.ctx.employees.update(
                current.model_copy(
                    update={"relieving_letter_file_id": file_id, "drive_folder_id": folder}
                ),
                expected_version=current.version,
            )
        return saved, letter

    async def _record(
        self, h: HrHandle, employee_id: uuid.UUID, status: WelcomeStatus, error: str | None
    ) -> None:
        async with h.ctx.lock(h.org.id):
            current = await h.ctx.employees.get(h.org.id, employee_id)
            await h.ctx.employees.update(
                current.model_copy(
                    update={
                        "relieving_status": status,
                        "relieving_error": error,
                        "relieving_sent_at": utc_now()
                        if status == WelcomeStatus.SENT
                        else current.relieving_sent_at,
                    }
                ),
                expected_version=current.version,
            )
