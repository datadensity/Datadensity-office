"""Versioned API router. Each feature module adds its router here."""

from fastapi import APIRouter

from app.api.deps import ArrangeDriveAfterChange, OrganizationGuard
from app.api.routes import (
    accounting,
    approvals,
    auth,
    banking,
    channels,
    contacts,
    copilot,
    documents,
    employees,
    expenses,
    feedback,
    finance,
    health,
    integrations,
    invoices,
    join,
    mail_memory,
    maintenance,
    messages,
    organizations,
    payroll,
    portal,
    reimbursements,
    spreadsheet,
    webhooks,
)

api_router = APIRouter()
# Not organisation-scoped (or, for webhooks, authenticated by signatures).
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(integrations.router)
api_router.include_router(webhooks.router)
# The onboarding form: authenticated by the link's token (D-048).
api_router.include_router(join.router)
# The employee portal: its own code + PIN session, or a reset link's token (D-049).
api_router.include_router(portal.router)

# Every route here that has an {organization_id} is refused to non-members
# before anything else runs (deps.organization_guard).
scoped = APIRouter(dependencies=[OrganizationGuard, ArrangeDriveAfterChange])
scoped.include_router(organizations.router)
for module_router in (
    spreadsheet.router,
    contacts.customers,
    contacts.vendors,
    invoices.router,
    expenses.router,
    banking.router,
    employees.router,
    payroll.router,
    reimbursements.router,
    finance.router,
    documents.router,
    copilot.router,
    approvals.router,
    channels.router,
    messages.router,
    mail_memory.router,
    accounting.router,
    maintenance.router,
    feedback.router,
):
    scoped.include_router(module_router)
api_router.include_router(scoped)
