"""Keeping an organisation's data healthy (plan §11): background work,
spreadsheet backups and restore, integrity checks. Managers only; restoring
is for the owner.

GET  /organizations/{id}/jobs                      waiting / failed background work
POST /organizations/{id}/jobs/{job_id}/retry       run a failed job again
GET  /organizations/{id}/backups                   spreadsheet backups in Drive
POST /organizations/{id}/backups                   back up now
POST /organizations/{id}/backups/{backup_id}/restore   the owner: make a backup live
GET  /organizations/{id}/integrity                 the latest integrity check
POST /organizations/{id}/integrity                 check now (rows and cross-record)
"""

import uuid

from fastapi import APIRouter, status

from app.api.deps import CurrentUserDep, MaintenanceDep, OrganizationServiceDep
from app.api.schemas.maintenance import (
    BackupOut,
    BackupsOut,
    FailedJobOut,
    IntegrityOut,
    JobsOut,
    JobSummaryOut,
    RestoreOut,
)
from app.core.errors import ConflictError
from app.core.rate_limit import RateLimit
from app.db.models import BackupKind, Role
from app.services.maintenance.backups import export_url
from app.services.organization_service import MANAGERS

router = APIRouter(prefix="/organizations/{organization_id}", tags=["maintenance"])


@router.get("/jobs", response_model=JobsOut)
async def jobs(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    maintenance: MaintenanceDep,
) -> JobsOut:
    await orgs.get_membership(user, organization_id, roles=MANAGERS)
    return JobsOut(
        summary=JobSummaryOut.of(await maintenance.monitor.summary(organization_id)),
        failed=[FailedJobOut.of(j) for j in await maintenance.monitor.failed(organization_id)],
    )


@router.post("/jobs/{job_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_job(
    organization_id: uuid.UUID,
    job_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    maintenance: MaintenanceDep,
) -> dict[str, str]:
    await orgs.get_membership(user, organization_id, roles=MANAGERS)
    if not await maintenance.queue.requeue(job_id, organization_id=organization_id):
        raise ConflictError(
            "This can't be retried: it is not a failed job, or a run of it is already waiting."
        )
    return {"status": "queued"}


@router.get("/backups", response_model=BackupsOut)
async def backups(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    maintenance: MaintenanceDep,
) -> BackupsOut:
    org = (await orgs.get_membership(user, organization_id, roles=MANAGERS)).organization
    return BackupsOut(
        automatic=org.automatic_backups,
        download_url=export_url(org.spreadsheet_id) if org.spreadsheet_id else None,
        backups=[BackupOut.of(b) for b in await maintenance.backups.list(org)],
    )


@router.post(
    "/backups",
    response_model=BackupOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[RateLimit("backup", per_minute=4, by="user")],
)
async def back_up_now(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    maintenance: MaintenanceDep,
) -> BackupOut:
    org = (await orgs.get_membership(user, organization_id, roles=MANAGERS)).organization
    return BackupOut.of(await maintenance.backups.create(org, BackupKind.MANUAL, user_id=user.id))


@router.post(
    "/backups/{backup_id}/restore",
    response_model=RestoreOut,
    dependencies=[RateLimit("restore", per_minute=2, by="user")],
)
async def restore_backup(
    organization_id: uuid.UUID,
    backup_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    maintenance: MaintenanceDep,
) -> RestoreOut:
    membership = await orgs.get_membership(user, organization_id, roles=frozenset({Role.OWNER}))
    org = membership.organization
    result = await maintenance.backups.restore(org, backup_id, user_id=user.id)
    return RestoreOut(
        state=result.status.state.value,
        spreadsheet_url=org.spreadsheet_url,
        previous_backup=BackupOut.of(result.previous_backup),
        accounting_paused=result.accounting_paused,
    )


@router.get("/integrity", response_model=IntegrityOut)
async def integrity(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    maintenance: MaintenanceDep,
) -> IntegrityOut:
    org = (await orgs.get_membership(user, organization_id, roles=MANAGERS)).organization
    return IntegrityOut.of(await maintenance.integrity.latest(org))


@router.post(
    "/integrity",
    response_model=IntegrityOut,
    dependencies=[RateLimit("spreadsheet", per_minute=10, by="user")],
)
async def check_integrity_now(
    organization_id: uuid.UUID,
    user: CurrentUserDep,
    orgs: OrganizationServiceDep,
    maintenance: MaintenanceDep,
) -> IntegrityOut:
    org = (await orgs.get_membership(user, organization_id, roles=MANAGERS)).organization
    if not org.spreadsheet_id:
        raise ConflictError("Create the finance spreadsheet first.")
    return IntegrityOut.of(await maintenance.integrity.run(org))
