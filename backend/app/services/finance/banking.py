"""Bank and cash accounts (D-047): accounts, entries, transfers, voids.

The invoice and expense services call `account_for`, `post` and `void_links`
while they hold the organisation's write lock; the public `BankingService`
methods take the lock themselves.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import AfterValidator, Field

from app.core.errors import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
    PermissionDeniedError,
)
from app.finance.banking import Balance, PassbookLine, balance, default_account, passbook
from app.finance.currency import minor_units, require_currency
from app.finance.lifecycle import InvalidTransition
from app.finance.money import quantize
from app.models.banking import (
    DIRECTION,
    AccountKind,
    AccountStatus,
    BankAccount,
    BankTransaction,
    TransactionKind,
    TransactionStatus,
)
from app.models.expenses import PaymentStatus
from app.models.invoices import InvoiceStatus
from app.services.finance.context import FinanceContext
from app.services.finance.inputs import Amount, Currency, InputModel, LongText, Name, ShortText

logger = logging.getLogger(__name__)

_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def _ifsc(value: str) -> str:
    value = value.strip().upper()
    if not _IFSC.match(value):
        raise ValueError("Not a valid IFSC code (e.g. HDFC0001234)")
    return value


Ifsc = Annotated[str, AfterValidator(_ifsc)]
# Opening balances may be negative: an overdraft or a credit card.
SignedAmount = Annotated[Decimal, Field(max_digits=18, decimal_places=3)]


class AccountInput(InputModel):
    name: Name
    kind: AccountKind = AccountKind.BANK
    bank_name: ShortText | None = None
    account_number: ShortText | None = None
    ifsc: Ifsc | None = None
    # Omit for the organisation's base currency. Fixed once money has moved.
    currency: Currency | None = None
    opening_balance: SignedAmount = Decimal(0)
    # Omit for today.
    opening_date: date | None = None
    notes: LongText | None = None


class EntryInput(InputModel):
    """Money in or out that isn't an invoice or an expense: bank interest,
    charges, a loan, the owner putting money in."""

    kind: Literal[TransactionKind.DEPOSIT, TransactionKind.WITHDRAWAL]
    account_id: UUID
    transaction_date: date
    amount: Amount
    party: Name | None = None
    reference: ShortText | None = None
    description: LongText | None = None


class TransferInput(InputModel):
    from_account_id: UUID
    to_account_id: UUID
    transaction_date: date
    amount: Amount
    reference: ShortText | None = None
    description: LongText | None = None


class VoidInput(InputModel):
    version: int = Field(description="The transaction version you last read.")
    reason: ShortText | None = None


class AccountRequired(DomainValidationError):
    code = "account_required"


@dataclass(frozen=True)
class AccountView:
    account: BankAccount
    balance: Balance
    passbook: list[PassbookLine] | None = None  # single-account responses only


# --- Helpers for the invoice and expense services (caller holds the lock) ----------------


async def account_for(
    ctx: FinanceContext, account_id: UUID | None, currency: str
) -> BankAccount | None:
    """The account money moves through: the one named, else the default one.

    None only while the organisation has no accounts at all (D-047: nothing
    changes until the first account exists).
    """
    if account_id:
        try:
            account = await ctx.bank_accounts.get(ctx.organization_id, account_id)
        except NotFoundError:
            raise DomainValidationError("That bank account doesn't exist.") from None
        if account.status != AccountStatus.ACTIVE:
            raise DomainValidationError(f"{account.name} is archived. Choose another account.")
    else:
        accounts = await ctx.bank_accounts.list(ctx.organization_id)
        if not accounts:
            return None
        found = default_account(accounts)
        if found is None:
            raise AccountRequired("Choose which account the money went through.")
        account = found
    if account.currency != currency:
        raise DomainValidationError(
            f"{account.name} holds {account.currency}; this is in {currency}. "
            "Choose an account in the same currency.",
            details={"account_currency": account.currency, "currency": currency},
        )
    return account


async def post(
    ctx: FinanceContext,
    account: BankAccount,
    kind: TransactionKind,
    amount: Decimal,
    when: date,
    *,
    invoice_id: UUID | None = None,
    expense_id: UUID | None = None,
    transfer_id: UUID | None = None,
    party: str | None = None,
    reference: str | None = None,
    description: str | None = None,
    source: str = "manual",
    idempotency_key: str | None = None,
) -> BankTransaction:
    _check_amount(amount, account.currency)
    amount = quantize(amount, account.currency)  # "1000" is stored as "1000.00"
    return await ctx.bank_transactions.create(
        BankTransaction(
            organization_id=ctx.organization_id,
            account_id=account.id,
            account_name=account.name,
            transaction_date=when,
            kind=kind,
            direction=DIRECTION[kind],
            amount=amount,
            currency=account.currency,
            invoice_id=invoice_id,
            expense_id=expense_id,
            transfer_id=transfer_id,
            party=party,
            reference=reference,
            description=description,
            source=source,
        ),
        idempotency_key=idempotency_key,
    )


async def linked(
    ctx: FinanceContext, *, invoice_id: UUID | None = None, expense_id: UUID | None = None
) -> list[BankTransaction]:
    """Posted transactions of one invoice or expense, oldest first."""
    found = [
        t
        for t in await ctx.bank_transactions.list(ctx.organization_id)
        if t.status == TransactionStatus.POSTED
        and (
            (invoice_id is not None and t.invoice_id == invoice_id)
            or (expense_id is not None and t.expense_id == expense_id)
        )
    ]
    return sorted(found, key=lambda t: (t.transaction_date, t.created_at))


async def readable_transactions(ctx: FinanceContext) -> list[BankTransaction] | None:
    """For read-only views: None instead of an error while a spreadsheet hasn't
    been upgraded to hold transactions yet (D-047)."""
    try:
        return await ctx.bank_transactions.list(ctx.organization_id)
    except Exception:
        logger.warning("bank transactions unreadable", exc_info=True)
        return None


async def mark_void(
    ctx: FinanceContext, txn: BankTransaction, reason: str | None
) -> BankTransaction:
    return await ctx.bank_transactions.update(
        txn.model_copy(update={"status": TransactionStatus.VOID, "void_reason": reason}),
        expected_version=txn.version,
    )


def _check_amount(amount: Decimal, currency: str) -> None:
    if amount <= 0:
        raise DomainValidationError("The amount must be more than zero.")
    if quantize(amount, currency) != amount:
        raise DomainValidationError(
            f"{currency} amounts have at most {minor_units(currency)} decimal places."
        )


# --- The service ---------------------------------------------------------------------------


class BankingService:
    def __init__(self, ctx: FinanceContext) -> None:
        self._ctx = ctx
        self._org = ctx.organization_id

    # Reads ---------------------------------------------------------------------------

    async def accounts(self, *, include_archived: bool = False) -> list[AccountView]:
        accounts = await self._ctx.bank_accounts.list(self._org)
        transactions = await self._ctx.bank_transactions.list(self._org)
        views = [
            AccountView(a, balance(a, transactions))
            for a in accounts
            if include_archived or a.status == AccountStatus.ACTIVE
        ]
        return sorted(
            views,
            key=lambda v: (
                v.account.status != AccountStatus.ACTIVE,
                not v.account.is_default,
                v.account.created_at,
            ),
        )

    async def account(self, account_id: UUID) -> AccountView:
        account = await self._ctx.bank_accounts.get(self._org, account_id)
        transactions = await self._ctx.bank_transactions.list(self._org)
        return AccountView(account, balance(account, transactions), passbook(account, transactions))

    async def transactions(
        self,
        *,
        account_id: UUID | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        include_void: bool = True,
    ) -> list[BankTransaction]:
        found = [
            t
            for t in await self._ctx.bank_transactions.list(self._org)
            if (account_id is None or t.account_id == account_id)
            and (date_from is None or t.transaction_date >= date_from)
            and (date_to is None or t.transaction_date <= date_to)
            and (include_void or t.status == TransactionStatus.POSTED)
        ]
        return sorted(found, key=lambda t: (t.transaction_date, t.created_at), reverse=True)

    # Accounts ------------------------------------------------------------------------

    async def create_account(
        self, data: AccountInput, *, idempotency_key: str | None = None
    ) -> AccountView:
        self._require_manager()
        async with self._ctx.lock(self._org):
            if idempotency_key and (
                done := await self._ctx.bank_accounts.existing(self._org, idempotency_key)
            ):
                return await self._view(done)
            accounts = await self._ctx.bank_accounts.list(self._org)
            self._refuse_taken_name(data.name, accounts)
            currency = require_currency(data.currency or self._ctx.base_currency)
            self._check_opening(data.opening_balance, currency)
            account = BankAccount(
                organization_id=self._org,
                name=data.name,
                kind=data.kind,
                bank_name=data.bank_name,
                account_number=data.account_number,
                ifsc=data.ifsc,
                currency=currency,
                opening_balance=quantize(data.opening_balance, currency),
                opening_date=data.opening_date or self._ctx.today(),
                # The first account is the default until someone picks another.
                is_default=not any(a.status == AccountStatus.ACTIVE for a in accounts),
                notes=data.notes,
                source="manual",
            )
            saved = await self._ctx.bank_accounts.create(account, idempotency_key=idempotency_key)
            return await self._view(saved)

    async def update_account(
        self, account_id: UUID, data: AccountInput, *, version: int
    ) -> AccountView:
        self._require_manager()
        async with self._ctx.lock(self._org):
            current = await self._ctx.bank_accounts.get(self._org, account_id)
            self._check_version(current.version, version, "account")
            others = [
                a for a in await self._ctx.bank_accounts.list(self._org) if a.id != account_id
            ]
            self._refuse_taken_name(data.name, others)
            currency = require_currency(data.currency or current.currency)
            if currency != current.currency and await self._has_transactions(account_id):
                raise DomainValidationError(
                    "Money has already moved through this account, so its currency can't change."
                )
            self._check_opening(data.opening_balance, currency)
            changed = current.model_copy(
                update={
                    "name": data.name,
                    "kind": data.kind,
                    "bank_name": data.bank_name,
                    "account_number": data.account_number,
                    "ifsc": data.ifsc,
                    "currency": currency,
                    "opening_balance": quantize(data.opening_balance, currency),
                    "opening_date": data.opening_date or current.opening_date,
                    "notes": data.notes,
                }
            )
            saved = await self._ctx.bank_accounts.update(changed, expected_version=version)
            return await self._view(saved)

    async def set_default(self, account_id: UUID, *, version: int) -> AccountView:
        self._require_manager()
        async with self._ctx.lock(self._org):
            current = await self._ctx.bank_accounts.get(self._org, account_id)
            self._check_version(current.version, version, "account")
            if current.status != AccountStatus.ACTIVE:
                raise InvalidTransition("Restore the account before making it the default.")
            for other in await self._ctx.bank_accounts.list(self._org):
                if other.is_default and other.id != account_id:
                    await self._ctx.bank_accounts.update(
                        other.model_copy(update={"is_default": False}),
                        expected_version=other.version,
                    )
            saved = current
            if not current.is_default:
                saved = await self._ctx.bank_accounts.update(
                    current.model_copy(update={"is_default": True}), expected_version=version
                )
            return await self._view(saved)

    async def set_archived(self, account_id: UUID, archived: bool, *, version: int) -> AccountView:
        self._require_manager()
        async with self._ctx.lock(self._org):
            current = await self._ctx.bank_accounts.get(self._org, account_id)
            self._check_version(current.version, version, "account")
            status = AccountStatus.ARCHIVED if archived else AccountStatus.ACTIVE
            saved = await self._ctx.bank_accounts.update(
                current.model_copy(
                    update={"status": status, "is_default": current.is_default and not archived}
                ),
                expected_version=version,
            )
            return await self._view(saved)

    # Money -----------------------------------------------------------------------------

    async def record_entry(
        self, data: EntryInput, *, idempotency_key: str | None = None
    ) -> BankTransaction:
        self._require_manager()
        async with self._ctx.lock(self._org):
            if idempotency_key and (
                done := await self._ctx.bank_transactions.existing(self._org, idempotency_key)
            ):
                return done
            account = await self._active(data.account_id)
            return await post(
                self._ctx,
                account,
                data.kind,
                data.amount,
                data.transaction_date,
                party=data.party,
                reference=data.reference,
                description=data.description,
                idempotency_key=idempotency_key,
            )

    async def transfer(
        self, data: TransferInput, *, idempotency_key: str | None = None
    ) -> list[BankTransaction]:
        """Two transactions sharing a transfer id: out of one account, into the other."""
        self._require_manager()
        if data.from_account_id == data.to_account_id:
            raise DomainValidationError("Choose two different accounts.")
        async with self._ctx.lock(self._org):
            source = await self._active(data.from_account_id)
            target = await self._active(data.to_account_id)
            if source.currency != target.currency:
                raise DomainValidationError(
                    "Transfers between accounts in different currencies aren't supported yet."
                )
            out_key = f"{idempotency_key}:out" if idempotency_key else None
            in_key = f"{idempotency_key}:in" if idempotency_key else None
            done = out_key and await self._ctx.bank_transactions.existing(self._org, out_key)
            transfer_id = done.transfer_id if done else uuid4()
            common = {
                "transfer_id": transfer_id,
                "reference": data.reference,
                "description": data.description,
            }
            out = done or await post(
                self._ctx,
                source,
                TransactionKind.TRANSFER_OUT,
                data.amount,
                data.transaction_date,
                party=target.name,
                idempotency_key=out_key,
                **common,
            )
            into = await post(
                self._ctx,
                target,
                TransactionKind.TRANSFER_IN,
                data.amount,
                data.transaction_date,
                party=source.name,
                idempotency_key=in_key,
                **common,
            )
            return [out, into]

    async def void(self, transaction_id: UUID, data: VoidInput) -> list[BankTransaction]:
        """Undo a mistake. A receipt lowers its invoice's amount paid again, a
        payment marks its expense unpaid, and a transfer is voided on both sides."""
        self._require_manager()
        async with self._ctx.lock(self._org):
            txn = await self._ctx.bank_transactions.get(self._org, transaction_id)
            self._check_version(txn.version, data.version, "transaction")
            if txn.status == TransactionStatus.VOID:
                raise InvalidTransition("This transaction is already void.")
            reason = data.reason or "Voided"
            voided = [await mark_void(self._ctx, txn, reason)]
            if txn.transfer_id:
                for other in await self._ctx.bank_transactions.list(self._org):
                    if (
                        other.transfer_id == txn.transfer_id
                        and other.id != txn.id
                        and other.status == TransactionStatus.POSTED
                    ):
                        voided.append(await mark_void(self._ctx, other, reason))
            if txn.invoice_id:
                await self._unpay_invoice(txn.invoice_id, txn.amount)
            if txn.expense_id:
                await self._unpay_expense(txn.expense_id)
            return voided

    # Internals -----------------------------------------------------------------------

    async def _unpay_invoice(self, invoice_id: UUID, amount: Decimal) -> None:
        invoice = await self._ctx.invoices.get(self._org, invoice_id)
        paid = max(invoice.amount_paid - amount, Decimal(0))
        status = invoice.status
        if invoice.status in (InvoiceStatus.PAID, InvoiceStatus.PARTIALLY_PAID):
            status = InvoiceStatus.PARTIALLY_PAID if paid > 0 else InvoiceStatus.SENT
        await self._ctx.invoices.update(
            invoice.model_copy(update={"amount_paid": paid, "status": status}),
            expected_version=invoice.version,
        )

    async def _unpay_expense(self, expense_id: UUID) -> None:
        expense = await self._ctx.expenses.get(self._org, expense_id)
        if expense.payment_status == PaymentStatus.PAID:
            await self._ctx.expenses.update(
                expense.model_copy(update={"payment_status": PaymentStatus.UNPAID}),
                expected_version=expense.version,
            )

    async def _view(self, account: BankAccount) -> AccountView:
        transactions = await self._ctx.bank_transactions.list(self._org)
        return AccountView(account, balance(account, transactions))

    async def _active(self, account_id: UUID) -> BankAccount:
        try:
            account = await self._ctx.bank_accounts.get(self._org, account_id)
        except NotFoundError:
            raise DomainValidationError("That bank account doesn't exist.") from None
        if account.status != AccountStatus.ACTIVE:
            raise DomainValidationError(f"{account.name} is archived.")
        return account

    async def _has_transactions(self, account_id: UUID) -> bool:
        return any(
            t.account_id == account_id for t in await self._ctx.bank_transactions.list(self._org)
        )

    def _require_manager(self) -> None:
        if not self._ctx.is_manager:
            raise PermissionDeniedError("Only owners and admins can change bank accounts.")

    @staticmethod
    def _check_opening(amount: Decimal, currency: str) -> None:
        if quantize(amount, currency) != amount:
            raise DomainValidationError(
                f"{currency} amounts have at most {minor_units(currency)} decimal places."
            )

    @staticmethod
    def _refuse_taken_name(name: str, accounts: list[BankAccount]) -> None:
        if any(a.name.casefold() == name.casefold() for a in accounts):
            raise ConflictError(f"An account named {name} already exists.")

    @staticmethod
    def _check_version(actual: int, expected: int, what: str) -> None:
        if actual != expected:
            raise ConflictError(
                f"This {what} was changed by someone else. Reload and try again.",
                details={"expected_version": expected, "actual_version": actual},
            )
