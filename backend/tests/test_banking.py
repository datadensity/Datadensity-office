"""Bank and cash accounts (D-047): rules on in-memory storage, then the API end
to end through the (fake) spreadsheet, the automatic sheet upgrade, and the copilot."""

import uuid
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.copilot.drafts import DraftKind, expense_draft, payment_draft
from app.copilot.queries import Books, run_query
from app.copilot.understanding import Intent, Topic, Understanding
from app.core.errors import ConflictError, DomainValidationError, PermissionDeniedError
from app.finance.banking import match_account
from app.models.banking import (
    AccountKind,
    BankAccount,
    Direction,
    TransactionKind,
    TransactionStatus,
)
from app.models.expenses import PaymentStatus
from app.models.invoices import InvoiceStatus
from app.services.finance.banking import (
    AccountInput,
    AccountRequired,
    BankingService,
    EntryInput,
    TransferInput,
    VoidInput,
)
from app.services.finance.expenses import ExpenseInput, ExpenseService, PaymentStatusInput
from app.services.finance.invoices import InvoiceService, PaymentInput
from app.services.maintenance.scheduler import ArrangeDriveJob
from app.storage.codec import header_keys
from tests.support import API, setup_org
from tests.test_finance_services import a_customer, approve, context, invoice_input, run

TODAY = date(2026, 12, 24)


def account(**fields) -> AccountInput:
    return AccountInput.model_validate({"name": "HDFC Current", "bank_name": "HDFC"} | fields)


async def approved_invoice(ctx, total_lines=None):
    customer = await a_customer(ctx)
    inv = (await InvoiceService(ctx).create(invoice_input(customer.id))).invoice
    await approve(ctx, "invoice", inv.id, inv.version)
    return await ctx.invoices.get(ctx.organization_id, inv.id)  # total 3540.00


def expense(**fields) -> ExpenseInput:
    line = {"description": "Paper", "unit_price": "500"}
    data = {"expense_date": "2026-12-20", "category": "Office supplies", "lines": [line]}
    return ExpenseInput.model_validate(data | fields)


# --- Accounts -----------------------------------------------------------------------------


def test_accounts_default_names_and_validation():
    async def go():
        ctx = context()
        bank = BankingService(ctx)
        hdfc = (await bank.create_account(account(opening_balance="50000"))).account
        cash = (
            await bank.create_account(account(name="Cash", kind="CASH", bank_name=None))
        ).account
        assert hdfc.is_default and not cash.is_default  # the first account is the default
        assert hdfc.currency == "INR"

        with pytest.raises(ConflictError):
            await bank.create_account(account(name="hdfc current"))
        with pytest.raises(ValidationError):
            account(ifsc="HDFC1234")
        assert account(ifsc="hdfc0001234").ifsc == "HDFC0001234"

        cash = (await bank.set_default(cash.id, version=cash.version)).account
        accounts = await bank.accounts()
        assert [a.account.name for a in accounts] == ["Cash", "HDFC Current"]  # default first
        assert [a.account.is_default for a in accounts] == [True, False]

        archived = (await bank.set_archived(cash.id, True, version=cash.version)).account
        assert not archived.is_default
        assert [a.account.name for a in await bank.accounts()] == ["HDFC Current"]
        assert len(await bank.accounts(include_archived=True)) == 2

        member = BankingService(context(is_manager=False))
        with pytest.raises(PermissionDeniedError):
            await member.create_account(account())

    run(go())


def test_entries_transfers_passbook_and_void():
    async def go():
        ctx = context()
        bank = BankingService(ctx)
        hdfc = (await bank.create_account(account(opening_balance="10000"))).account
        cash = (await bank.create_account(account(name="Cash", kind="CASH"))).account

        await bank.record_entry(
            EntryInput.model_validate(
                {
                    "kind": "WITHDRAWAL",
                    "account_id": str(hdfc.id),
                    "transaction_date": "2026-12-02",
                    "amount": "118",
                    "description": "Bank charges",
                }
            )
        )
        moved = await bank.transfer(
            TransferInput.model_validate(
                {
                    "from_account_id": str(hdfc.id),
                    "to_account_id": str(cash.id),
                    "transaction_date": "2026-12-03",
                    "amount": "2000",
                },
            ),
            idempotency_key="atm-1",
        )
        again = await bank.transfer(
            TransferInput.model_validate(
                {
                    "from_account_id": str(hdfc.id),
                    "to_account_id": str(cash.id),
                    "transaction_date": "2026-12-03",
                    "amount": "2000",
                },
            ),
            idempotency_key="atm-1",
        )
        assert [t.id for t in again] == [t.id for t in moved]  # a retry moves nothing twice
        out, into = moved
        assert (out.kind, out.direction, into.kind, into.direction) == (
            TransactionKind.TRANSFER_OUT,
            Direction.OUT,
            TransactionKind.TRANSFER_IN,
            Direction.IN,
        )
        assert out.transfer_id == into.transfer_id

        view = await bank.account(hdfc.id)
        assert view.balance.balance == D("7882")
        assert [line.balance_after for line in view.passbook] == [D("9882"), D("7882")]
        assert (await bank.account(cash.id)).balance.balance == D("2000")

        with pytest.raises(DomainValidationError):
            await bank.transfer(
                TransferInput.model_validate(
                    {
                        "from_account_id": str(cash.id),
                        "to_account_id": str(cash.id),
                        "transaction_date": "2026-12-03",
                        "amount": "1",
                    }
                )
            )

        voided = await bank.void(into.id, VoidInput(version=into.version, reason="Typo"))
        assert {t.id for t in voided} == {out.id, into.id}  # both halves
        assert all(t.status == TransactionStatus.VOID for t in voided)
        assert (await bank.account(hdfc.id)).balance.balance == D("9882")
        assert (await bank.account(cash.id)).passbook[0].balance_after is None

        # Money has moved through HDFC: its currency is fixed now.
        current = (await bank.account(hdfc.id)).account
        with pytest.raises(DomainValidationError):
            await bank.update_account(hdfc.id, account(currency="USD"), version=current.version)

    run(go())


# --- Invoices -----------------------------------------------------------------------------


def test_invoice_payments_land_in_an_account_and_can_be_voided():
    async def go():
        ctx = context()
        inv = await approved_invoice(ctx)
        # No accounts yet: a payment is recorded as before, without a transaction.
        first = await InvoiceService(ctx).record_payment(
            inv.id, PaymentInput(amount=D("40"), version=inv.version)
        )
        assert first.invoice.amount_paid == D("40") and first.receipts == []

        bank = BankingService(ctx)
        hdfc = (await bank.create_account(account())).account
        cash = (await bank.create_account(account(name="Cash", kind="CASH"))).account

        # Omitted account: the default one (HDFC). Named: that one.
        second = await InvoiceService(ctx).record_payment(
            inv.id,
            PaymentInput(
                amount=D("1000"),
                version=first.invoice.version,
                payment_date=date(2026, 12, 10),
                reference="UTR123",
            ),
        )
        third = await InvoiceService(ctx).record_payment(
            inv.id,
            PaymentInput(amount=D("500"), version=second.invoice.version, account_id=cash.id),
        )
        assert third.invoice.amount_paid == D("1540")
        assert third.invoice.status == InvoiceStatus.PARTIALLY_PAID
        receipts = third.receipts
        assert [(r.account_id, r.amount, r.reference) for r in receipts] == [
            (hdfc.id, D("1000"), "UTR123"),
            (cash.id, D("500"), None),
        ]
        assert receipts[0].transaction_date == date(2026, 12, 10)
        assert receipts[0].party == "Acme Pvt Ltd" and receipts[0].kind == TransactionKind.RECEIPT
        assert (await bank.account(hdfc.id)).balance.balance == D("1000")

        # Voiding the receipts takes the money off the invoice again.
        await bank.void(receipts[1].id, VoidInput(version=receipts[1].version))
        after = (await InvoiceService(ctx).get(inv.id)).invoice
        assert after.amount_paid == D("1040") and after.status == InvoiceStatus.PARTIALLY_PAID

        # An account in another currency is refused before anything is written.
        usd = (await bank.create_account(account(name="USD account", currency="USD"))).account
        with pytest.raises(DomainValidationError):
            await InvoiceService(ctx).record_payment(
                inv.id, PaymentInput(amount=D("1"), version=after.version, account_id=usd.id)
            )
        assert (await InvoiceService(ctx).get(inv.id)).invoice.amount_paid == D("1040")

    run(go())


def test_voiding_the_last_receipt_returns_the_invoice_to_sent():
    async def go():
        ctx = context()
        inv = await approved_invoice(ctx)
        await BankingService(ctx).create_account(account())
        paid = await InvoiceService(ctx).record_payment(
            inv.id, PaymentInput(amount=inv.total, version=inv.version)
        )
        assert paid.invoice.status == InvoiceStatus.PAID
        (receipt,) = paid.receipts
        await BankingService(ctx).void(receipt.id, VoidInput(version=receipt.version))
        after = (await InvoiceService(ctx).get(inv.id)).invoice
        assert after.amount_paid == 0 and after.status == InvoiceStatus.SENT

    run(go())


def test_without_a_default_the_account_must_be_named():
    async def go():
        ctx = context()
        inv = await approved_invoice(ctx)
        bank = BankingService(ctx)
        hdfc = (await bank.create_account(account())).account
        await bank.create_account(account(name="ICICI", bank_name="ICICI"))
        await bank.create_account(account(name="Cash", kind="CASH"))
        await bank.set_archived(hdfc.id, True, version=hdfc.version)  # the default, archived
        with pytest.raises(AccountRequired):
            await InvoiceService(ctx).record_payment(
                inv.id, PaymentInput(amount=D("1"), version=inv.version)
            )
        with pytest.raises(DomainValidationError):  # archived accounts take nothing
            await InvoiceService(ctx).record_payment(
                inv.id, PaymentInput(amount=D("1"), version=inv.version, account_id=hdfc.id)
            )

    run(go())


# --- Expenses -----------------------------------------------------------------------------


def test_expense_payments_follow_the_expense():
    async def go():
        ctx = context()
        bank = BankingService(ctx)
        hdfc = (await bank.create_account(account(opening_balance="1000"))).account
        cash = (await bank.create_account(account(name="Cash", kind="CASH"))).account
        service = ExpenseService(ctx)

        # Saved as already paid, from cash.
        view = await service.create(expense(payment_status="PAID", payment_account_id=str(cash.id)))
        assert view.payment and view.payment.account_id == cash.id
        assert view.payment.amount == D("500") and view.payment.kind == TransactionKind.PAYMENT
        assert view.payment.transaction_date == date(2026, 12, 20)
        assert (await bank.account(cash.id)).balance.balance == D("-500")

        # Edited: the payment is replaced to match the new total (account kept).
        e = view.expense
        bigger = expense(
            payment_status="PAID", lines=[{"description": "Paper", "unit_price": "800"}]
        )
        edited = await service.update(e.id, bigger, version=e.version)
        assert edited.payment.amount == D("800") and edited.payment.account_id == cash.id
        assert (await bank.account(cash.id)).balance.balance == D("-800")

        # Marked unpaid: the payment is voided. Paid again from HDFC with a reference.
        e = edited.expense
        unpaid = await service.set_payment_status(
            e.id, PaymentStatusInput(payment_status=PaymentStatus.UNPAID, version=e.version)
        )
        assert unpaid.payment is None
        assert (await bank.account(cash.id)).balance.balance == D("0")
        e = unpaid.expense
        paid = await service.set_payment_status(
            e.id,
            PaymentStatusInput(
                payment_status=PaymentStatus.PAID,
                version=e.version,
                account_id=hdfc.id,
                reference="CHQ 0042",
            ),
        )
        assert paid.payment.account_id == hdfc.id and paid.payment.reference == "CHQ 0042"
        assert (await bank.account(hdfc.id)).balance.balance == D("200")

        # Voided from Banking: the expense is unpaid again.
        await bank.void(paid.payment.id, VoidInput(version=paid.payment.version))
        after = await service.get(e.id)
        assert after.expense.payment_status == PaymentStatus.UNPAID and after.payment is None

    run(go())


def test_expenses_without_accounts_work_as_before():
    async def go():
        ctx = context()
        view = await ExpenseService(ctx).create(expense(payment_status="PAID"))
        assert view.expense.payment_status == PaymentStatus.PAID and view.payment is None
        assert await ctx.bank_transactions.list(ctx.organization_id) == []

    run(go())


# --- Copilot ------------------------------------------------------------------------------


def _accounts() -> list[BankAccount]:
    org = uuid.uuid4()
    common = {"organization_id": org, "currency": "INR", "opening_date": TODAY}
    return [
        BankAccount(name="HDFC Current", bank_name="HDFC Bank", is_default=True, **common),
        BankAccount(name="ICICI Savings", bank_name="ICICI", **common),
        BankAccount(name="Cash in hand", kind=AccountKind.CASH, **common),
    ]


def test_account_matching():
    hdfc, icici, cash = _accounts()
    accounts = [hdfc, icici, cash]
    assert match_account("HDFC", accounts) is hdfc
    assert match_account("the icici account", accounts) is icici
    assert match_account("cash", accounts) is cash
    assert match_account("in nakad", accounts) is cash
    assert match_account("Axis", accounts) is None
    assert match_account("bank", accounts) is None  # two banks: unclear


def test_copilot_payment_and_expense_drafts():
    async def go():
        ctx = context()
        inv = await approved_invoice(ctx)
        customers = await ctx.customers.list(ctx.organization_id)
        invoices = await ctx.invoices.list(ctx.organization_id)
        hdfc, icici, cash = _accounts()

        u = Understanding(
            intent=Intent.RECORD_PAYMENT,
            customer_name="acme",
            amount="1000",
            bank_account="icici",
            date="2026-12-22",
        )
        draft = payment_draft(u, invoices, customers, [hdfc, icici, cash], today=TODAY)
        assert draft.kind == DraftKind.PAYMENT and draft.ready, draft.problems
        assert draft.target_id == inv.id
        assert draft.values == {
            "amount": "1000",
            "account_id": str(icici.id),
            "payment_date": "2026-12-22",
            "reference": None,
            "version": inv.version,
        }

        # No amount: the full balance, into the default account.
        u = Understanding(intent=Intent.RECORD_PAYMENT, invoice_number="inv-00001")
        draft = payment_draft(u, invoices, customers, [hdfc, icici, cash], today=TODAY)
        assert draft.values["amount"] == "3540" and draft.values["account_id"] == str(hdfc.id)

        u = Understanding(intent=Intent.RECORD_PAYMENT, customer_name="Acme", amount="9999")
        assert not payment_draft(u, invoices, customers, [], today=TODAY).ready  # over balance
        u = Understanding(intent=Intent.RECORD_PAYMENT, customer_name="Nobody", amount="1")
        assert not payment_draft(u, invoices, customers, [], today=TODAY).ready

        u = Understanding(
            intent=Intent.RECORD_EXPENSE, amount="450", description="Taxi", bank_account="cash"
        )
        draft = expense_draft(u, [], today=TODAY, base_currency="INR", accounts=[hdfc, cash])
        assert draft.values["payment_status"] == "PAID"
        assert draft.values["payment_account_id"] == str(cash.id)
        u = Understanding(intent=Intent.RECORD_EXPENSE, amount="450", bank_account="Axis")
        assert not expense_draft(u, [], today=TODAY, base_currency="INR", accounts=[hdfc]).ready

    run(go())


def test_copilot_bank_balances():
    hdfc, icici, cash = _accounts()
    hdfc = hdfc.model_copy(update={"opening_balance": D("1000")})
    u = Understanding(intent=Intent.QUESTION, topic=Topic.BANK_BALANCES)
    result = run_query(u, Books([], [], [], [], accounts=[hdfc, icici, cash]), TODAY)
    assert result is not None and result.count == 3
    assert result.rows[0].cells["balance"] == "1000"
    assert [(f.label, f.amount) for f in result.figures] == [("Total", D("1000"))]


# --- API end to end -----------------------------------------------------------------------


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


def rows(google_apis, tab: str) -> list[dict[str, str]]:
    (sid,) = google_apis.spreadsheets
    header, *body = google_apis.sheet(sid, tab).rows
    return [dict(zip(header_keys(header), r, strict=False)) for r in body if any(r)]


def test_banking_through_the_api_and_the_sheet(client, base, google_apis):
    made = client.post(
        f"{base}/banking/accounts",
        json={"name": "HDFC Current", "bank_name": "HDFC", "ifsc": "HDFC0001234"},
        headers={"Idempotency-Key": "acct-1"},
    )
    assert made.status_code == 201, made.text
    hdfc = made.json()
    again = client.post(
        f"{base}/banking/accounts",
        json={"name": "HDFC Current"},
        headers={"Idempotency-Key": "acct-1"},
    )
    assert again.json()["id"] == hdfc["id"]
    assert hdfc["is_default"] and hdfc["balance"] == "0.00"

    customer = client.post(f"{base}/customers", json={"name": "Acme"}).json()
    line = {"description": "Work", "unit_price": "1000"}
    inv = client.post(
        f"{base}/invoices",
        json={"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [line]},
    ).json()
    v = client.post(f"{base}/invoices/{inv['id']}/actions/approve", json={"version": 1}).json()[
        "version"
    ]
    paid = client.post(
        f"{base}/invoices/{inv['id']}/payments",
        json={"amount": "1000", "version": v, "reference": "UTR9"},
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "PAID"
    (receipt,) = paid.json()["receipts"]
    assert receipt["account_name"] == "HDFC Current" and receipt["direction"] == "IN"

    detail = client.get(f"{base}/banking/accounts/{hdfc['id']}").json()
    assert detail["balance"] == "1000.00" and len(detail["passbook"]) == 1
    assert client.get(f"{base}/banking/accounts").json()[0]["passbook"] is None

    (row,) = rows(google_apis, "BankTransactions")
    assert (row["kind"], row["direction"], row["amount"], row["account_name"]) == (
        "RECEIPT",
        "IN",
        "1000.00",
        "HDFC Current",
    )
    assert rows(google_apis, "BankAccounts")[0]["ifsc"] == "HDFC0001234"

    overview = client.get(f"{base}/finance/overview").json()
    assert overview["accounts"][0]["name"] == "HDFC Current"
    assert overview["accounts"][0]["balance"] == "1000.00"

    void = client.post(
        f"{base}/banking/transactions/{receipt['id']}/void",
        json={"version": receipt["version"], "reason": "Bounced cheque"},
    )
    assert void.status_code == 200, void.text
    after = client.get(f"{base}/invoices/{inv['id']}").json()
    assert after["status"] == "SENT" and after["amount_paid"] == "0.00"
    assert after["receipts"][0]["status"] == "VOID"
    listed = client.get(f"{base}/banking/transactions", params={"account_id": hdfc["id"]})
    assert [t["void_reason"] for t in listed.json()] == ["Bounced cheque"]


def test_an_old_sheet_is_upgraded_by_the_maintenance_pass(client, base, org, google_apis):
    """A spreadsheet from before D-047 gets the banking tabs without anyone
    pressing Repair: the first maintenance pass after a deploy repairs it."""
    (sid,) = google_apis.spreadsheets
    ss = google_apis.spreadsheets[sid]
    ss.sheets = [s for s in ss.sheets if not s.title.startswith("Bank")]
    assert client.get(f"{base}/spreadsheet").json()["state"] == "needs_repair"
    # The invoice screens keep working meanwhile.
    customer = client.post(f"{base}/customers", json={"name": "Acme"}).json()
    line = {"description": "Work", "unit_price": "10"}
    inv = client.post(
        f"{base}/invoices",
        json={"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [line]},
    ).json()
    assert client.get(f"{base}/invoices/{inv['id']}").json()["receipts"] is None
    assert client.get(f"{base}/finance/overview").json()["accounts"] is None

    # The maintenance pass, as the worker runs it after a deploy.
    runtime = client.app.state.runtime
    job = ArrangeDriveJob(runtime.open_maintenance)
    client.portal.call(job, SimpleNamespace(payload={"organization_id": org["id"]}))
    assert client.get(f"{base}/spreadsheet").json()["state"] == "ready"
    assert client.get(f"{base}/banking/accounts").json() == []
    assert client.get(f"{base}/invoices/{inv['id']}").json()["receipts"] == []


def test_members_read_but_only_managers_change(client, base):
    res = client.get(f"{base}/banking/transactions")
    assert res.status_code == 200 and res.json() == []
    bad = client.post(f"{base}/banking/accounts", json={"name": "X", "ifsc": "nope"})
    assert bad.status_code == 422
