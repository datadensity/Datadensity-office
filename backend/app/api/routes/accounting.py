"""Accounting software (plan §10).

GET    /organizations/{id}/accounting                    availability, connection, settings
GET    /organizations/{id}/accounting/options            accounts and tax rates in the books
PUT    /organizations/{id}/accounting/settings           accounts, post as, sync on/off, sync from
POST   /organizations/{id}/accounting/sync               sync now
DELETE /organizations/{id}/accounting                    disconnect
GET    /organizations/{id}/accounting/records            the sync log  ?status=, entity_id=
POST   /organizations/{id}/accounting/records/{rid}/retry

Connecting is a browser redirect (routes/integrations.py: /integrations/xero/...).
"""

import uuid

from fastapi import APIRouter, Request, Response, status

from app.api.deps import AccountingSetupDep, CurrentUserDep, FinanceDep
from app.api.schemas.accounting import (
    AccountingConnectionOut,
    AccountingOut,
    LedgerOptionsOut,
    SyncRecordOut,
)
from app.models.accounting import SyncStatus
from app.services.accounting.setup import SettingsInput, retry, sync_log

router = APIRouter(prefix="/organizations/{organization_id}/accounting", tags=["accounting"])


@router.get("", response_model=AccountingOut)
async def overview(
    organization_id: uuid.UUID, user: CurrentUserDep, setup: AccountingSetupDep
) -> AccountingOut:
    return AccountingOut.of(await setup.overview(user, organization_id))


@router.get("/options", response_model=LedgerOptionsOut)
async def options(
    organization_id: uuid.UUID, user: CurrentUserDep, setup: AccountingSetupDep
) -> LedgerOptionsOut:
    return LedgerOptionsOut.of(await setup.options(user, organization_id))


@router.put("/settings", response_model=AccountingConnectionOut)
async def update_settings(
    organization_id: uuid.UUID,
    body: SettingsInput,
    user: CurrentUserDep,
    setup: AccountingSetupDep,
) -> AccountingConnectionOut:
    return AccountingConnectionOut.of(await setup.update_settings(user, organization_id, body))


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
async def sync_now(
    organization_id: uuid.UUID, user: CurrentUserDep, setup: AccountingSetupDep
) -> dict[str, str]:
    await setup.sync_now(user, organization_id)
    return {"status": "queued"}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(
    organization_id: uuid.UUID, user: CurrentUserDep, setup: AccountingSetupDep
) -> Response:
    await setup.disconnect(user, organization_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/records", response_model=list[SyncRecordOut])
async def records(
    finance: FinanceDep,
    status: SyncStatus | None = None,
    entity_id: uuid.UUID | None = None,
) -> list[SyncRecordOut]:
    rows = await sync_log(finance, status=status, entity_id=entity_id)
    return [SyncRecordOut.of(r, label) for r, label in rows]


@router.post("/records/{record_id}/retry", response_model=SyncRecordOut)
async def retry_record(
    record_id: uuid.UUID, request: Request, finance: FinanceDep
) -> SyncRecordOut:
    return SyncRecordOut.of(await retry(finance, request.app.state.job_queue, record_id), "")
