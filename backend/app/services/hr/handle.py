"""One organisation's HR, opened without a signed-in person: for the public
onboarding form and the welcome job (D-048). Built by Runtime.open_hr."""

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Organization
from app.services.finance.context import FinanceContext
from app.services.hr.files import EmployeeFiles


class HrUnavailable(Exception):
    """The organisation is gone, or has no spreadsheet or Drive folder yet."""


@dataclass
class HrHandle:
    db: AsyncSession
    org: Organization
    ctx: FinanceContext
    files: EmployeeFiles


OpenHr = Callable[[uuid.UUID, str], AbstractAsyncContextManager[HrHandle]]
