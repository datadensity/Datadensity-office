"""Pure banking rules (D-047): balances, the passbook, and picking an account."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.models.banking import (
    AccountKind,
    AccountStatus,
    BankAccount,
    BankTransaction,
    Direction,
    TransactionStatus,
)

ZERO = Decimal(0)


def posted(transactions: Iterable[BankTransaction]) -> list[BankTransaction]:
    return [t for t in transactions if t.status == TransactionStatus.POSTED]


@dataclass(frozen=True)
class Balance:
    money_in: Decimal
    money_out: Decimal
    balance: Decimal  # opening + in - out


def balance(account: BankAccount, transactions: Iterable[BankTransaction]) -> Balance:
    mine = [t for t in posted(transactions) if t.account_id == account.id]
    money_in = sum((t.amount for t in mine if t.direction == Direction.IN), ZERO)
    money_out = sum((t.amount for t in mine if t.direction == Direction.OUT), ZERO)
    return Balance(money_in, money_out, account.opening_balance + money_in - money_out)


@dataclass(frozen=True)
class PassbookLine:
    transaction: BankTransaction
    balance_after: Decimal | None  # None for void lines


def passbook(account: BankAccount, transactions: Iterable[BankTransaction]) -> list[PassbookLine]:
    """The account's transactions, oldest first, with the running balance."""
    mine = sorted(
        (t for t in transactions if t.account_id == account.id),
        key=lambda t: (t.transaction_date, t.created_at),
    )
    running = account.opening_balance
    lines = []
    for t in mine:
        if t.status == TransactionStatus.POSTED:
            running += t.signed
            lines.append(PassbookLine(t, running))
        else:
            lines.append(PassbookLine(t, None))
    return lines


def default_account(accounts: Sequence[BankAccount]) -> BankAccount | None:
    """The account to use when none is named: the default one, or the only one."""
    active = [a for a in accounts if a.status == AccountStatus.ACTIVE]
    flagged = next((a for a in active if a.is_default), None)
    if flagged:
        return flagged
    return active[0] if len(active) == 1 else None


_KIND_WORDS: dict[AccountKind, tuple[str, ...]] = {
    AccountKind.CASH: ("cash", "petty", "nakad", "naqad"),
    AccountKind.CARD: ("card",),
    AccountKind.WALLET: ("wallet", "paytm", "phonepe"),
    AccountKind.BANK: ("bank",),
}
# Words that say nothing about which account is meant.
_GENERIC = frozenset(
    {"a", "ac", "c", "the", "account", "bank", "current", "savings", "saving", "in", "hand", "of"}
)


def _words(text: str) -> set[str]:
    return set("".join(c if c.isalnum() else " " for c in text.casefold()).split())


def match_account(text: str, accounts: Sequence[BankAccount]) -> BankAccount | None:
    """The active account a person meant: "HDFC", "cash", "the ICICI account".

    An exact name wins; then the one account whose name or bank shares a
    distinctive word with the text; then a kind word ("cash") when exactly one
    account is of that kind. None when it is unclear.
    """
    text = text.strip()
    if not text:
        return None
    active = [a for a in accounts if a.status == AccountStatus.ACTIVE]
    exact = [a for a in active if a.name.casefold() == text.casefold()]
    if len(exact) == 1:
        return exact[0]
    said = _words(text) - _GENERIC
    named = [a for a in active if ((_words(a.name) | _words(a.bank_name or "")) - _GENERIC) & said]
    if len(named) == 1:
        return named[0]
    if named:
        return None
    lowered = text.casefold()
    for kind, words in _KIND_WORDS.items():
        if any(w in lowered for w in words):
            of_kind = [a for a in active if a.kind == kind]
            if len(of_kind) == 1:
                return of_kind[0]
    return None
