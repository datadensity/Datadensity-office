from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.api.deps import HealthServiceDep, JobMonitorDep, SettingsDep
from app.api.schemas.maintenance import JobSummaryOut
from app.services.health_service import ReadinessReport

router = APIRouter(prefix="/health", tags=["health"])


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    environment: str


@router.get("", response_model=LivenessResponse)
async def liveness(settings: SettingsDep) -> LivenessResponse:
    """The process is up and serving HTTP."""
    return LivenessResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment.value,
    )


@router.get("/jobs", response_model=JobSummaryOut)
async def jobs(monitor: JobMonitorDep, response: Response) -> JobSummaryOut:
    """Background work across the deployment, for an uptime monitor: 503 when
    due jobs have waited over 10 minutes (workers down or overloaded). Counts
    only; nothing about any organisation."""
    summary = await monitor.summary()
    if summary.behind:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return JobSummaryOut.of(summary)


@router.get("/ready", response_model=ReadinessReport)
async def readiness(health: HealthServiceDep, response: Response) -> ReadinessReport:
    """Every dependency this instance needs is reachable."""
    report = await health.readiness()
    if report.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
