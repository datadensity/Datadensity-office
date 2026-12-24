"""Response shapes for the banking API (D-047). Request bodies are the service
inputs (`services/finance/banking.py`), plus a `version` on updates."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.finance.banking import PassbookLine
from app.models.banking import (
    AccountKind,
    AccountStatus,
    BankTransaction,
    Direction,
    TransactionKind,
    TransactionStatus,
)
from app.services.finance.banking import AccountInput, AccountView


class AccountUpdate(AccountInput):
    version: int


class TransactionOut(BaseModel):
    id: UUID
    version: int
    status: TransactionStatus
    account_id: UUID
    account_name: str | None
    transaction_date: date
    kind: TransactionKind
    direction: Direction
    amount: Decimal
    currency: str
    invoice_id: UUID | None
    expense_id: UUID | None
    transfer_id: UUID | None
    party: str | None
    reference: str | None
    description: str | None
    void_reason: str | None
    created_at: datetime

    @classmethod
    def of(cls, t: BankTransaction) -> "TransactionOut":
        return cls.model_validate(t, from_attributes=True)


class PassbookLineOut(BaseModel):
    transaction: TransactionOut
    balance_after: Decimal | None

    @classmethod
    def of(cls, line: PassbookLine) -> "PassbookLineOut":
        return cls(
            transaction=TransactionOut.of(line.transaction), balance_after=line.balance_after
        )


class AccountOut(BaseModel):
    id: UUID
    version: int
    status: AccountStatus
    name: str
    kind: AccountKind
    bank_name: str | None
    account_number: str | None
    ifsc: str | None
    currency: str
    opening_balance: Decimal
    opening_date: date
    is_default: bool
    notes: str | None
    money_in: Decimal
    money_out: Decimal
    balance: Decimal
    created_at: datetime
    updated_at: datetime
    passbook: list[PassbookLineOut] | None  # oldest first; single-account responses only

    @classmethod
    def of(cls, v: AccountView) -> "AccountOut":
        a = v.account
        return cls(
            id=a.id,
            version=a.version,
            status=a.status,
            name=a.name,
            kind=a.kind,
            bank_name=a.bank_name,
            account_number=a.account_number,
            ifsc=a.ifsc,
            currency=a.currency,
            opening_balance=a.opening_balance,
            opening_date=a.opening_date,
            is_default=a.is_default,
            notes=a.notes,
            money_in=v.balance.money_in,
            money_out=v.balance.money_out,
            balance=v.balance.balance,
            created_at=a.created_at,
            updated_at=a.updated_at,
            passbook=None if v.passbook is None else [PassbookLineOut.of(p) for p in v.passbook],
        )
