"""Scheduled integrity checks: every row on its own (storage/integrity.py) and
the records against each other (finance/consistency.py). The latest result of
each organisation is kept in the database and shown in Settings."""

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import IntegrityReport, Organization
from app.finance.consistency import Books, check_consistency
from app.services.spreadsheet_service import SpreadsheetService

logger = logging.getLogger(__name__)

MAX_STORED_ISSUES = 300
ACTOR = "system:integrity"


class IntegrityService:
    def __init__(self, db: AsyncSession, spreadsheets: SpreadsheetService) -> None:
        self._db = db
        self._spreadsheets = spreadsheets

    async def latest(self, org: Organization) -> IntegrityReport | None:
        return await self._db.get(IntegrityReport, org.id)

    async def run(self, org: Organization) -> IntegrityReport:
        issues: list[dict[str, object]] = []
        error: str | None = None
        try:
            for tab in await self._spreadsheets.integrity(org):
                issues.extend(
                    {"tab": tab.tab, "row": i.row, "record_id": i.record_id, "problem": i.problem}
                    for i in tab.issues
                )
            books = await self._books(org)
            issues.extend(
                {"tab": i.tab, "row": None, "record_id": str(i.record_id), "problem": i.problem}
                for i in check_consistency(books)
            )
        except AppError as exc:
            # A row that cannot be read stops the cross-record check; the row
            # check above has already said which.
            error = exc.message
            logger.warning("integrity check incomplete", extra={"reason": exc.message})

        report = await self._db.get(IntegrityReport, org.id)
        if report is None:
            report = IntegrityReport(organization_id=org.id)
            self._db.add(report)
        report.checked_at = utc_now()
        report.issue_count = len(issues)
        report.issues = issues[:MAX_STORED_ISSUES]
        report.error = error
        await self._db.commit()
        logger.info(
            "integrity checked",
            extra={"organization_id": str(org.id), "issues": len(issues), "error": bool(error)},
        )
        return report

    async def _books(self, org: Organization) -> Books:
        ctx = self._spreadsheets.organization_context(org, is_manager=True, actor=ACTOR)
        tabs = await asyncio.gather(
            ctx.customers.list(org.id),
            ctx.vendors.list(org.id),
            ctx.invoices.list(org.id),
            ctx.invoice_items.list(org.id),
            ctx.expenses.list(org.id),
            ctx.expense_items.list(org.id),
            ctx.documents.list(org.id),
            ctx.approvals.list(org.id),
            ctx.accounting.list(org.id),
        )
        return Books(*tabs)
