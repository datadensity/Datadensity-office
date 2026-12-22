"""Finance overview and reference data.

GET /organizations/{id}/finance/summary
GET /organizations/{id}/finance/overview     summary, what is waiting, recent activity
GET /organizations/{id}/finance/attention    counts for the sidebar
GET /reference/finance     currencies, expense categories, defaults (no sign-in needed)
"""

from fastapi import APIRouter

from app.api.deps import FinanceDep
from app.api.schemas.finance import AttentionOut, CurrencyOut, OverviewOut, ReferenceOut
from app.finance.categories import EXPENSE_CATEGORIES
from app.finance.currency import CURRENCIES
from app.services.finance.invoices import DEFAULT_PAYMENT_TERMS_DAYS
from app.services.finance.overview import attention, overview
from app.services.finance.summary import FinanceSummary, summarise

router = APIRouter(tags=["finance"])


@router.get("/organizations/{organization_id}/finance/summary", response_model=FinanceSummary)
async def finance_summary(finance: FinanceDep) -> FinanceSummary:
    return await summarise(finance)


@router.get("/organizations/{organization_id}/finance/overview", response_model=OverviewOut)
async def finance_overview(finance: FinanceDep) -> OverviewOut:
    return OverviewOut.of(await overview(finance))


@router.get("/organizations/{organization_id}/finance/attention", response_model=AttentionOut)
async def finance_attention(finance: FinanceDep) -> AttentionOut:
    return AttentionOut.of(await attention(finance))


@router.get("/reference/finance", response_model=ReferenceOut)
async def finance_reference() -> ReferenceOut:
    return ReferenceOut(
        currencies=[CurrencyOut(code=c, minor_units=u) for c, u in sorted(CURRENCIES.items())],
        expense_categories=list(EXPENSE_CATEGORIES),
        default_payment_terms_days=DEFAULT_PAYMENT_TERMS_DAYS,
    )
