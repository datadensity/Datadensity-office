"""Bank and cash accounts (D-047).

GET   /organizations/{id}/banking/accounts                    ?include_archived=
POST  /organizations/{id}/banking/accounts                    Idempotency-Key
GET   /organizations/{id}/banking/accounts/{aid}              with the passbook
PUT   /organizations/{id}/banking/accounts/{aid}
POST  /organizations/{id}/banking/accounts/{aid}/default | /archive | /restore
GET   /organizations/{id}/banking/transactions                ?account_id=&date_from=&date_to=
POST  /organizations/{id}/banking/entries                     Idempotency-Key  (deposit, withdrawal)
POST  /organizations/{id}/banking/transfers                   Idempotency-Key
POST  /organizations/{id}/banking/transactions/{tid}/void
"""

import uuid
from datetime import date

from fastapi import APIRouter, status

from app.api.deps import FinanceDep
from app.api.params import IdempotencyKey
from app.api.schemas.banking import AccountOut, AccountUpdate, TransactionOut
from app.services.finance.banking import (
    AccountInput,
    BankingService,
    EntryInput,
    TransferInput,
    VoidInput,
)
from app.services.finance.inputs import VersionIn

router = APIRouter(prefix="/organizations/{organization_id}/banking", tags=["banking"])


@router.get("/accounts", response_model=list[AccountOut])
async def list_accounts(finance: FinanceDep, include_archived: bool = False) -> list[AccountOut]:
    views = await BankingService(finance).accounts(include_archived=include_archived)
    return [AccountOut.of(v) for v in views]


@router.post("/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
async def create_account(
    body: AccountInput, finance: FinanceDep, idempotency_key: IdempotencyKey = None
) -> AccountOut:
    view = await BankingService(finance).create_account(body, idempotency_key=idempotency_key)
    return AccountOut.of(view)


@router.get("/accounts/{account_id}", response_model=AccountOut)
async def get_account(account_id: uuid.UUID, finance: FinanceDep) -> AccountOut:
    return AccountOut.of(await BankingService(finance).account(account_id))


@router.put("/accounts/{account_id}", response_model=AccountOut)
async def update_account(
    account_id: uuid.UUID, body: AccountUpdate, finance: FinanceDep
) -> AccountOut:
    view = await BankingService(finance).update_account(account_id, body, version=body.version)
    return AccountOut.of(view)


@router.post("/accounts/{account_id}/default", response_model=AccountOut)
async def make_default(account_id: uuid.UUID, body: VersionIn, finance: FinanceDep) -> AccountOut:
    return AccountOut.of(
        await BankingService(finance).set_default(account_id, version=body.version)
    )


@router.post("/accounts/{account_id}/archive", response_model=AccountOut)
async def archive_account(
    account_id: uuid.UUID, body: VersionIn, finance: FinanceDep
) -> AccountOut:
    view = await BankingService(finance).set_archived(account_id, True, version=body.version)
    return AccountOut.of(view)


@router.post("/accounts/{account_id}/restore", response_model=AccountOut)
async def restore_account(
    account_id: uuid.UUID, body: VersionIn, finance: FinanceDep
) -> AccountOut:
    view = await BankingService(finance).set_archived(account_id, False, version=body.version)
    return AccountOut.of(view)


@router.get("/transactions", response_model=list[TransactionOut])
async def list_transactions(
    finance: FinanceDep,
    account_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[TransactionOut]:
    found = await BankingService(finance).transactions(
        account_id=account_id, date_from=date_from, date_to=date_to
    )
    return [TransactionOut.of(t) for t in found]


@router.post("/entries", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
async def record_entry(
    body: EntryInput, finance: FinanceDep, idempotency_key: IdempotencyKey = None
) -> TransactionOut:
    txn = await BankingService(finance).record_entry(body, idempotency_key=idempotency_key)
    return TransactionOut.of(txn)


@router.post("/transfers", response_model=list[TransactionOut], status_code=status.HTTP_201_CREATED)
async def transfer(
    body: TransferInput, finance: FinanceDep, idempotency_key: IdempotencyKey = None
) -> list[TransactionOut]:
    done = await BankingService(finance).transfer(body, idempotency_key=idempotency_key)
    return [TransactionOut.of(t) for t in done]


@router.post("/transactions/{transaction_id}/void", response_model=list[TransactionOut])
async def void_transaction(
    transaction_id: uuid.UUID, body: VoidInput, finance: FinanceDep
) -> list[TransactionOut]:
    """Voids it (both halves of a transfer). A receipt lowers its invoice's amount
    paid; an expense payment marks the expense unpaid."""
    return [TransactionOut.of(t) for t in await BankingService(finance).void(transaction_id, body)]
