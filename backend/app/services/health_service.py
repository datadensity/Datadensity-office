"""Liveness and readiness checks.

Integrations register a readiness check here as they are added (Google APIs,
Redis, ...). `/health/ready` fails if any registered check fails, so a load
balancer stops routing traffic to an instance that cannot serve requests.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import BaseModel

logger = logging.getLogger(__name__)

ReadinessCheck = Callable[[], Awaitable[None]]
"""A check passes by returning and fails by raising."""


class CheckResult(BaseModel):
    name: str
    ok: bool
    error: str | None = None


class ReadinessReport(BaseModel):
    status: Literal["ok", "degraded"]
    checks: list[CheckResult]


class HealthService:
    def __init__(self, timeout_seconds: float = 3.0) -> None:
        self._checks: dict[str, ReadinessCheck] = {}
        self._timeout = timeout_seconds

    def register(self, name: str, check: ReadinessCheck) -> None:
        self._checks[name] = check

    async def readiness(self) -> ReadinessReport:
        results = await asyncio.gather(*(self._run(n, c) for n, c in self._checks.items()))
        return ReadinessReport(
            status="ok" if all(r.ok for r in results) else "degraded",
            checks=list(results),
        )

    async def _run(self, name: str, check: ReadinessCheck) -> CheckResult:
        try:
            await asyncio.wait_for(check(), timeout=self._timeout)
            return CheckResult(name=name, ok=True)
        except Exception as exc:  # noqa: BLE001 — any failure marks the check as failed
            logger.warning("readiness check failed", extra={"check": name, "error": repr(exc)})
            return CheckResult(name=name, ok=False, error=type(exc).__name__)
