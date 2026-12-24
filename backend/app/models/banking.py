"""Bank and cash accounts and the money moving through them (D-047).

Stored in the BankAccounts and BankTransactions tabs. A transaction's amount is
always positive; `direction` says whether money came in or went out. Balances
are calculated from the transactions (finance/banking.py), never stored.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.models.base import BaseRecord


class AccountKind(StrEnum):
    BANK = "BANK"
    CASH = "CASH"
    CARD = "CARD"  # a credit card: its balance is usually below zero
    WALLET = "WALLET"  # UPI wallets, Paytm and the like


class AccountStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"  # hidden from pickers; history and balance stay


class BankAccount(BaseRecord):
    status: AccountStatus = AccountStatus.ACTIVE
    name: str  # "HDFC Current", "Cash in hand"
    kind: AccountKind = AccountKind.BANK
    bank_name: str | None = None
    account_number: str | None = None
    ifsc: str | None = None
    currency: str
    opening_balance: Decimal = Decimal(0)  # may be negative (an overdraft, a card)
    opening_date: date
    is_default: bool = False
    notes: str | None = None


class Direction(StrEnum):
    IN = "IN"
    OUT = "OUT"


class TransactionKind(StrEnum):
    RECEIPT = "RECEIPT"  # a payment recorded on an invoice
    PAYMENT = "PAYMENT"  # an expense paid
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    DEPOSIT = "DEPOSIT"  # other money in
    WITHDRAWAL = "WITHDRAWAL"  # other money out


DIRECTION: dict[TransactionKind, Direction] = {
    TransactionKind.RECEIPT: Direction.IN,
    TransactionKind.TRANSFER_IN: Direction.IN,
    TransactionKind.DEPOSIT: Direction.IN,
    TransactionKind.PAYMENT: Direction.OUT,
    TransactionKind.TRANSFER_OUT: Direction.OUT,
    TransactionKind.WITHDRAWAL: Direction.OUT,
}


class TransactionStatus(StrEnum):
    POSTED = "POSTED"
    VOID = "VOID"  # a mistake undone; kept for the record, left out of balances


class BankTransaction(BaseRecord):
    status: TransactionStatus = TransactionStatus.POSTED
    account_id: UUID
    # The account's name when saved, for people reading the sheet.
    account_name: str | None = None
    transaction_date: date
    kind: TransactionKind
    direction: Direction
    amount: Decimal  # always > 0
    currency: str
    invoice_id: UUID | None = None  # RECEIPT
    expense_id: UUID | None = None  # PAYMENT
    transfer_id: UUID | None = None  # both halves of a transfer
    party: str | None = None  # who paid or was paid, as written
    reference: str | None = None  # UTR, cheque or card slip number
    description: str | None = None
    void_reason: str | None = None

    @property
    def signed(self) -> Decimal:
        return self.amount if self.direction == Direction.IN else -self.amount
