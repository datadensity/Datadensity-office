"""Customers and vendors: the same endpoints for both (plan §4.1, §4.2).

    GET    /organizations/{id}/customers            ?q=&include_archived=
    POST   /organizations/{id}/customers            ?allow_duplicate=   Idempotency-Key
    GET    /organizations/{id}/customers/match      ?name=&email=&tax_id=
    GET    /organizations/{id}/customers/{cid}
    PUT    /organizations/{id}/customers/{cid}      ?allow_duplicate=
    POST   /organizations/{id}/customers/{cid}/archive | /restore
    GET    /organizations/{id}/customers/{cid}/history
(and the same under /vendors.)
"""

import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Query, status

from app.api.deps import FinanceDep
from app.api.params import AllowDuplicate, IdempotencyKey
from app.api.schemas.finance import (
    CurrencyTotalsOut,
    CustomerHistoryOut,
    CustomerMatchOut,
    CustomerUpdate,
    ExpenseOut,
    InvoiceOut,
    VendorHistoryOut,
    VendorMatchOut,
    VendorTotalsOut,
    VendorUpdate,
)
from app.finance.matching import ContactKeys
from app.models.contacts import Customer, Vendor
from app.services.finance.contacts import (
    ContactService,
    CustomerInput,
    VendorInput,
    customer_service,
    vendor_service,
)
from app.services.finance.context import FinanceContext
from app.services.finance.expenses import ExpenseService
from app.services.finance.inputs import VersionIn
from app.services.finance.invoices import InvoiceService


def _contact_router(
    *,
    path: str,
    tag: str,
    model: type,
    create_body: type,
    update_body: type,
    match_out: Any,
    service: Callable[[FinanceContext], ContactService[Any, Any]],
) -> APIRouter:
    router = APIRouter(prefix=f"/organizations/{{organization_id}}/{path}", tags=[tag])

    @router.get("", response_model=list[model])  # type: ignore[valid-type]
    async def search(
        finance: FinanceDep, q: str | None = None, include_archived: bool = False
    ) -> list[Any]:
        return await service(finance).search(q=q, include_archived=include_archived)

    @router.post("", response_model=model, status_code=status.HTTP_201_CREATED)
    async def create(
        body: create_body,  # type: ignore[valid-type]
        finance: FinanceDep,
        idempotency_key: IdempotencyKey = None,
        allow_duplicate: AllowDuplicate = False,
    ) -> Any:
        return await service(finance).create(
            body, allow_duplicate=allow_duplicate, idempotency_key=idempotency_key
        )

    @router.get("/match", response_model=list[match_out])
    async def match(
        finance: FinanceDep,
        name: Annotated[str, Query(min_length=1)],
        email: str | None = None,
        tax_id: str | None = None,
    ) -> list[Any]:
        """Existing records that look like the same business, and why."""
        found = await service(finance).match(ContactKeys(name=name, email=email, tax_id=tax_id))
        return [match_out.of(m) for m in found]

    @router.get("/{contact_id}", response_model=model)
    async def get(contact_id: uuid.UUID, finance: FinanceDep) -> Any:
        return await service(finance).get(contact_id)

    @router.put("/{contact_id}", response_model=model)
    async def update(
        contact_id: uuid.UUID,
        body: update_body,  # type: ignore[valid-type]
        finance: FinanceDep,
        allow_duplicate: AllowDuplicate = False,
    ) -> Any:
        return await service(finance).update(
            contact_id, body, version=body.version, allow_duplicate=allow_duplicate
        )

    @router.post("/{contact_id}/archive", response_model=model)
    async def archive(contact_id: uuid.UUID, body: VersionIn, finance: FinanceDep) -> Any:
        return await service(finance).set_archived(contact_id, True, version=body.version)

    @router.post("/{contact_id}/restore", response_model=model)
    async def restore(contact_id: uuid.UUID, body: VersionIn, finance: FinanceDep) -> Any:
        return await service(finance).set_archived(contact_id, False, version=body.version)

    return router


customers = _contact_router(
    path="customers",
    tag="customers",
    model=Customer,
    create_body=CustomerInput,
    update_body=CustomerUpdate,
    match_out=CustomerMatchOut,
    service=customer_service,
)
vendors = _contact_router(
    path="vendors",
    tag="vendors",
    model=Vendor,
    create_body=VendorInput,
    update_body=VendorUpdate,
    match_out=VendorMatchOut,
    service=vendor_service,
)


@customers.get("/{contact_id}/history", response_model=CustomerHistoryOut)
async def customer_history(contact_id: uuid.UUID, finance: FinanceDep) -> CustomerHistoryOut:
    customer = await customer_service(finance).get(contact_id)
    invoices, totals = await InvoiceService(finance).for_customer(contact_id)
    return CustomerHistoryOut(
        customer=customer,
        invoices=[InvoiceOut.of(v) for v in invoices],
        totals=[CurrencyTotalsOut.of(t) for t in totals],
    )


@vendors.get("/{contact_id}/history", response_model=VendorHistoryOut)
async def vendor_history(contact_id: uuid.UUID, finance: FinanceDep) -> VendorHistoryOut:
    vendor = await vendor_service(finance).get(contact_id)
    expenses, totals = await ExpenseService(finance).for_vendor(contact_id)
    return VendorHistoryOut(
        vendor=vendor,
        expenses=[ExpenseOut.of(v) for v in expenses],
        totals=[VendorTotalsOut.of(t) for t in totals],
    )
