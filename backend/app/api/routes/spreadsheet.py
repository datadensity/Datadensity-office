"""An organisation's Google Spreadsheet: status, create/repair, integrity check."""

import uuid

from fastapi import APIRouter

from app.api.deps import CurrentUserDep, OrganizationServiceDep, SpreadsheetServiceDep
from app.api.schemas.spreadsheet import IntegrityReportOut, SpreadsheetStatusOut, TabReportOut
from app.core.rate_limit import RateLimit
from app.services.organization_service import MANAGERS

router = APIRouter(prefix="/organizations/{organization_id}/spreadsheet", tags=["spreadsheet"])


@router.get("", response_model=SpreadsheetStatusOut)
async def spreadsheet_status(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> SpreadsheetStatusOut:
    """Checks the live spreadsheet against the expected structure (read-only)."""
    membership = await orgs.get_membership(user, organization_id)
    return SpreadsheetStatusOut.of(await spreadsheets.status(membership.organization))


# Repair and the integrity check read every tab: heavy on the Sheets quota.
@router.post(
    "",
    response_model=SpreadsheetStatusOut,
    dependencies=[RateLimit("spreadsheet", per_minute=10, by="user")],
)
async def provision_spreadsheet(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> SpreadsheetStatusOut:
    """Creates the spreadsheet, or repairs it if it exists. Safe to repeat."""
    membership = await orgs.get_membership(user, organization_id, roles=MANAGERS)
    return SpreadsheetStatusOut.of(await spreadsheets.provision(membership.organization))


@router.post(
    "/integrity-check",
    response_model=IntegrityReportOut,
    dependencies=[RateLimit("spreadsheet", per_minute=10, by="user")],
)
async def integrity_check(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    spreadsheets: SpreadsheetServiceDep,
) -> IntegrityReportOut:
    """Scans every row for problems (duplicates, manual edits, bad ids). Read-only."""
    membership = await orgs.get_membership(user, organization_id)
    reports = await spreadsheets.integrity(membership.organization)
    return IntegrityReportOut(
        ok=all(not r.issues for r in reports), tabs=[TabReportOut.of(r) for r in reports]
    )
