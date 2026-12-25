"""Files a payslip in the employee's Drive folder and emails it (D-051).

Queued for each payslip when a payroll is marked paid. The pay is already
recorded, so a failure only shows on the payslip (with a Resend button);
only a temporary Google failure is tried again.
"""

import logging
import uuid
from collections.abc import Callable

from app.core.errors import NotFoundError
from app.db.base import utc_now
from app.hr import payslip
from app.hr.payslip_email import PayslipMail, build
from app.integrations.google_api import (
    GoogleApi,
    GoogleApiError,
    GoogleReauthRequired,
    GoogleTransientError,
)
from app.jobs.queue import ClaimedJob
from app.jobs.worker import JobError
from app.models.employees import Employee
from app.models.payroll import Payslip
from app.payroll.pay import Month
from app.services.hr.access import portal_url
from app.services.hr.documents import legal_name, payslip_details
from app.services.hr.handle import HrHandle, HrUnavailable, OpenHr
from app.services.hr.mail import NO_SEND, CantSend, gmail_sender

logger = logging.getLogger(__name__)

HR_ACTOR = "system:hr"


class PayslipEmailJob:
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
        payslip_id = uuid.UUID(job.payload["payslip_id"])
        try:
            async with self._open_hr(job.organization_id, HR_ACTOR) as h:
                await self._run(h, payslip_id, last_attempt=job.attempts >= job.max_attempts)
        except HrUnavailable as exc:
            raise JobError(
                "The organisation's spreadsheet or Drive is not ready.", retryable=False
            ) from exc

    async def _run(self, h: HrHandle, payslip_id: uuid.UUID, *, last_attempt: bool) -> None:
        try:
            slip = await h.ctx.payslips.get(h.org.id, payslip_id)
            employee = await h.ctx.employees.get(h.org.id, slip.employee_id)
        except NotFoundError:
            return
        pdf = payslip.render(payslip_details(h.org, slip, employee, h.org.base_currency))
        try:
            slip = await self._file(h, slip, employee, pdf)
            if not employee.email:
                await self._record(h, payslip_id, "FAILED", "No email address.")
                return
            gmail, sender = await gmail_sender(h.db, h.org.id, self._api)
            message = build(
                PayslipMail(
                    organization=legal_name(h.org),
                    sender_email=sender,
                    employee_name=employee.name,
                    employee_email=employee.email,
                    employee_code=employee.employee_code,
                    month_label=Month.parse(slip.month).label,
                    month=slip.month,
                    portal_url=portal_url(self._frontend),
                ),
                payslip_pdf=pdf,
            )
            await gmail.send(message.as_bytes())
        except CantSend as exc:
            await self._record(h, payslip_id, "FAILED", str(exc))
            return
        except GoogleTransientError as exc:
            if last_attempt:
                await self._record(h, payslip_id, "FAILED", "Google didn't respond. Press Resend.")
                return
            raise JobError("Google is unavailable; trying again.", retryable=True) from exc
        except GoogleReauthRequired:
            await self._record(h, payslip_id, "FAILED", NO_SEND)
            return
        except GoogleApiError as exc:
            await self._record(h, payslip_id, "FAILED", f"Google refused it: {exc.message}")
            return
        await self._record(h, payslip_id, "SENT", None)
        logger.info(
            "payslip sent",
            extra={"organization_id": str(h.org.id), "payslip_id": str(payslip_id)},
        )

    async def _file(self, h: HrHandle, slip: Payslip, e: Employee, pdf: bytes) -> Payslip:
        folder = e.drive_folder_id or await h.files.folder(e)
        file_id = await h.files.put(
            e.id,
            folder,
            f"payslip:{slip.month}",
            f"Payslip {slip.month} {e.employee_code}.pdf",
            "application/pdf",
            pdf,
            replace=slip.payslip_file_id,
        )
        if file_id == slip.payslip_file_id:
            return slip
        async with h.ctx.lock(h.org.id):
            current = await h.ctx.payslips.get(h.org.id, slip.id)
            return await h.ctx.payslips.update(
                current.model_copy(update={"payslip_file_id": file_id}),
                expected_version=current.version,
            )

    async def _record(
        self, h: HrHandle, payslip_id: uuid.UUID, status: str, error: str | None
    ) -> None:
        async with h.ctx.lock(h.org.id):
            current = await h.ctx.payslips.get(h.org.id, payslip_id)
            await h.ctx.payslips.update(
                current.model_copy(
                    update={
                        "email_status": status,
                        "email_error": error,
                        "emailed_at": utc_now() if status == "SENT" else current.emailed_at,
                    }
                ),
                expected_version=current.version,
            )
