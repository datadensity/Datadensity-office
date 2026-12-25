"""Emails an employee that their claim was approved, rejected or paid (D-049).

A courtesy: the decision is already saved and visible in the portal, so a
failure is logged, never retried forever, and changes nothing else. Only a
temporary Google failure is tried again.
"""

import logging
import uuid
from collections.abc import Callable

from app.core.errors import NotFoundError
from app.hr.claim_email import ClaimEvent, ClaimNotice, build
from app.integrations.google_api import (
    GoogleApi,
    GoogleApiError,
    GoogleReauthRequired,
    GoogleTransientError,
)
from app.jobs.queue import ClaimedJob
from app.jobs.worker import JobError
from app.services.hr.access import portal_url
from app.services.hr.documents import legal_name
from app.services.hr.handle import HrUnavailable, OpenHr
from app.services.hr.mail import CantSend, gmail_sender

logger = logging.getLogger(__name__)

HR_ACTOR = "system:hr"


class ReimbursementNoticeJob:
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
        claim_id = uuid.UUID(job.payload["reimbursement_id"])
        event = ClaimEvent(job.payload["event"])
        log = {"organization_id": str(job.organization_id), "reimbursement_id": str(claim_id)}
        try:
            async with self._open_hr(job.organization_id, HR_ACTOR) as h:
                try:
                    claim = await h.ctx.reimbursements.get(h.org.id, claim_id)
                    employee = await h.ctx.employees.get(h.org.id, claim.employee_id)
                except NotFoundError:
                    return
                if not employee.email:
                    logger.info("claim notice skipped: no email", extra=log)
                    return
                gmail, sender = await gmail_sender(h.db, h.org.id, self._api)
                message = build(
                    ClaimNotice(
                        event=event,
                        organization=legal_name(h.org),
                        sender_email=sender,
                        employee_name=employee.name,
                        employee_email=employee.email,
                        claim_number=claim.claim_number,
                        category=claim.category,
                        description=claim.description,
                        expense_date=claim.expense_date,
                        amount=claim.amount,
                        currency=claim.currency,
                        note=claim.decision_note,
                        payment_reference=claim.payment_reference,
                        portal_url=portal_url(self._frontend),
                    )
                )
                await gmail.send(message.as_bytes())
        except HrUnavailable as exc:
            raise JobError("The organisation's spreadsheet is not ready.", retryable=False) from exc
        except CantSend as exc:
            logger.warning("claim notice not sent", extra={**log, "reason": str(exc)})
            return
        except GoogleReauthRequired:
            logger.warning("claim notice not sent", extra={**log, "reason": "reconnect Gmail"})
            return
        except GoogleTransientError as exc:
            raise JobError("Google is unavailable; trying again.", retryable=True) from exc
        except GoogleApiError as exc:
            logger.warning("claim notice refused", extra={**log, "reason": exc.message})
            return
        logger.info("claim notice sent", extra={**log, "event": event.value})
