"""Accounting software (plan §10): mapping rules, then Xero end to end through
fake Sheets and a fake Xero (connect, settings, sync, idempotency, voiding,
refusals and retries, revoked access, disconnect)."""

import uuid
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import update

from app.accounting.adapter import DocumentKind, LedgerAccount, TaxRate
from app.accounting.mapping import (
    LedgerSettings,
    MappingError,
    default_settings,
    idempotency_key,
    tax_code,
)
from app.db.base import utc_now
from app.db.models import AccountingConnection, Job
from app.storage.codec import header_keys
from tests.fake_xero import GOOD_CODE, FakeXero
from tests.support import API, FRONTEND, setup_org, sign_in

LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}

# --- Pure rules -----------------------------------------------------------------------


def _rate(code: str, rate: str, revenue: bool, expense: bool) -> TaxRate:
    return TaxRate(code, code, Decimal(rate), revenue, expense)


def test_tax_rates_match_by_percentage_and_side():
    rates = [
        _rate("OUT18", "18.0000", True, False),
        _rate("IN18", "18.0000", False, True),
        _rate("A18", "18", True, False),  # a tie: the lowest code wins
        _rate("NONE", "0", True, True),
    ]
    assert tax_code(Decimal("18.00"), DocumentKind.SALE, rates) == "A18"
    assert tax_code(Decimal("18"), DocumentKind.BILL, rates) == "IN18"
    assert tax_code(Decimal("0"), DocumentKind.BILL, rates) == "NONE"
    with pytest.raises(MappingError, match="no tax rate of 5% for purchases"):
        tax_code(Decimal("5"), DocumentKind.BILL, rates)


def test_defaults_keys_and_dates():
    accounts = [
        LedgerAccount("260", "Other", True, False),
        LedgerAccount("200", "Sales", True, False),
        LedgerAccount("400", "General", False, True),
    ]
    s = default_settings(accounts, date(2026, 12, 21))
    assert (s.sales_account, s.expense_account, s.enabled) == ("200", "400", False)
    assert s.sync_from == date(2026, 12, 21)
    assert LedgerSettings.of(s.data()) == s

    org, rec = uuid.uuid4(), uuid.uuid4()
    first = idempotency_key(org, "invoice", rec, 0)
    assert first == idempotency_key(org, "invoice", rec, 0)  # every retry: the same key
    assert first != idempotency_key(org, "invoice", rec, 1)  # after a refusal: a new one
    assert len(first) <= 128


# --- End to end -----------------------------------------------------------------------


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


@pytest.fixture
def sheet(google_apis):
    def rows(tab: str) -> list[dict[str, str]]:
        (sid,) = google_apis.spreadsheets
        header, *body = google_apis.sheet(sid, tab).rows
        return [dict(zip(header_keys(header), r, strict=False)) for r in body if any(r)]

    return rows


@pytest.fixture
def run(jobs, db):
    """Run every queued job now, delayed ones (after an approval, retries) included."""

    async def due(session):
        await session.execute(update(Job).values(run_after=utc_now()))

    def go() -> int:
        db(due)
        return jobs()

    return go


def connect(client, org) -> None:
    start = client.get(
        f"{API}/integrations/xero/connect",
        params={"organization_id": org["id"]},
        follow_redirects=False,
    )
    assert start.status_code == 302
    url = urlparse(start.headers["location"])
    assert url.netloc == "login.xero.com"
    query = parse_qs(url.query)
    assert "accounting.invoices" in query["scope"][0]
    done = client.get(
        f"{API}/integrations/xero/callback",
        params={"code": GOOD_CODE, "state": query["state"][0]},
        follow_redirects=False,
    )
    assert done.headers["location"] == f"{FRONTEND}/integrations?connected=xero"


def turn_on(client, base, **changes) -> dict:
    settings = client.get(f"{base}/accounting").json()["connection"]["settings"]
    body = {**settings, "enabled": True, "sync_from": "2026-01-01", **changes}
    res = client.put(f"{base}/accounting/settings", json=body)
    assert res.status_code == 200, res.text
    return res.json()


def approved_invoice(client, base, customer="Acme Pvt Ltd", lines=(LINE,)) -> dict:
    email = f"ap@{customer.split()[0].lower()}.test"
    c = client.post(f"{base}/customers", json={"name": customer, "email": email}).json()
    body = {"customer_id": c["id"], "issue_date": "2026-12-01", "lines": list(lines)}
    inv = client.post(f"{base}/invoices", json=body).json()
    res = client.post(f"{base}/invoices/{inv['id']}/actions/approve", json={"version": 1})
    assert res.json()["status"] == "APPROVED", res.text
    return client.get(f"{base}/invoices/{inv['id']}").json()


def log(client, base, entity_id: str) -> dict:
    (row,) = client.get(f"{base}/accounting/records", params={"entity_id": entity_id}).json()
    return row


def test_connect_settings_and_permissions(client, google, base, org, xero: FakeXero):
    before = client.get(f"{base}/accounting").json()
    assert (before["available"], before["connection"]) == (True, None)

    connect(client, org)
    conn = client.get(f"{base}/accounting").json()["connection"]
    assert (conn["tenant_name"], conn["status"]) == ("Acme Books", "ACTIVE")
    s = conn["settings"]
    # Defaults: Xero's standard accounts, drafts, and syncing off until someone checks them.
    assert (s["sales_account"], s["expense_account"], s["post_as"]) == ("200", "429", "draft")
    assert s["enabled"] is False and s["sync_from"]

    options = client.get(f"{base}/accounting/options").json()
    assert [a["code"] for a in options["accounts"] if a["revenue"]] == ["200", "260"]
    assert {r["code"] for r in options["tax_rates"]} == {"OUTPUT18", "INPUT18", "NONE"}

    wrong = client.put(
        f"{base}/accounting/settings", json={**s, "enabled": True, "sales_account": "429"}
    )
    assert wrong.status_code == 422 and "revenue account" in wrong.json()["error"]["message"]

    # A member sees the connection but can't change it.
    client.post(f"{base}/invitations", json={"email": "bob@example.com", "role": "MEMBER"})
    sign_in(client, google, sub="sub-bob", email="bob@example.com")
    assert client.get(f"{base}/accounting").json()["can_manage"] is False
    assert client.put(f"{base}/accounting/settings", json=s).status_code == 403
    assert client.post(f"{base}/accounting/sync").status_code == 403


def test_approved_records_reach_xero_once(client, base, org, xero: FakeXero, run, sheet):
    connect(client, org)
    inv = approved_invoice(client, base)
    run()
    assert xero.invoices == {}  # syncing is off until a person turns it on

    turn_on(client, base)
    run()
    (sale,) = xero.invoices.values()
    assert (sale["Type"], sale["Status"], sale["InvoiceNumber"]) == (
        "ACCREC",
        "DRAFT",
        inv["invoice_number"],
    )
    (line,) = sale["LineItems"]
    assert (line["AccountCode"], line["TaxType"], line["Quantity"], line["UnitAmount"]) == (
        "200",
        "OUTPUT18",
        2.0,
        1500.0,
    )
    (contact,) = xero.contacts.values()
    assert (contact["Name"], contact["EmailAddress"]) == ("Acme Pvt Ltd", "ap@acme.test")

    row = log(client, base, inv["id"])
    assert (row["sync_status"], row["external_ref"], row["external_number"]) == (
        "SYNCED",
        sale["InvoiceID"],
        inv["invoice_number"],
    )
    assert (
        "Created as" in row["history"][0]["note"]
        and "check the tax" not in row["history"][0]["note"]
    )
    # The external ID mapping lives in the spreadsheet; the invoice row itself is untouched.
    tab = {r["entity"]: r for r in sheet("AccountingSync")}
    assert tab["invoice"]["external_ref"] == sale["InvoiceID"] and "customer" in tab
    assert client.get(f"{base}/invoices/{inv['id']}").json()["version"] == inv["version"]

    # Syncing again sends nothing new.
    calls = len(xero.calls)
    client.post(f"{base}/accounting/sync")
    run()
    assert len(xero.invoices) == 1 and not any("PUT" in c for c in xero.calls[calls:])

    # An expense without a vendor becomes a bill from a placeholder contact,
    # on its category's account when one is mapped.
    turn_on(client, base, category_accounts={"Software and subscriptions": "463"})
    body = {
        "expense_date": "2026-12-05",
        "category": "Software and subscriptions",
        "reference": "BILL-77",
        "lines": [{"description": "Licence", "unit_price": "100", "tax_rate": "18"}],
    }
    exp = client.post(f"{base}/expenses", json=body).json()
    client.post(f"{base}/expenses/{exp['id']}/actions/approve", json={"version": 1})
    run()
    bill = next(i for i in xero.invoices.values() if i["Type"] == "ACCPAY")
    assert (bill["InvoiceNumber"], bill["LineItems"][0]["AccountCode"]) == ("BILL-77", "463")
    assert bill["LineItems"][0]["TaxType"] == "INPUT18" and bill["DueDate"] == "2026-12-05"
    assert xero.contacts[bill["Contact"]["ContactID"]]["Name"].startswith("Unspecified vendor")

    # Cancelling the invoice voids it there (a draft is deleted).
    current = client.get(f"{base}/invoices/{inv['id']}").json()
    res = client.post(
        f"{base}/invoices/{inv['id']}/actions/cancel", json={"version": current["version"]}
    )
    assert res.json()["status"] == "CANCELLED", res.text
    client.post(f"{base}/accounting/sync")
    run()
    assert xero.invoices[sale["InvoiceID"]]["Status"] == "DELETED"
    assert log(client, base, inv["id"])["sync_status"] == "VOIDED"


def test_lost_answers_do_not_duplicate_and_refusals_wait(client, base, org, xero, run):
    connect(client, org)
    turn_on(client, base, post_as="approved")

    # Xero creates the invoice but the answer is lost: the retry, with the same
    # idempotency key, gets the original instead of making a second one.
    xero.lose_next_create = True
    inv = approved_invoice(client, base)
    run()
    assert log(client, base, inv["id"])["sync_status"] == "PENDING"  # outcome unknown
    run()  # the job's retry
    assert len(xero.invoices) == 1
    row = log(client, base, inv["id"])
    assert row["sync_status"] == "SYNCED" and row["attempts"] == 2  # two tries, one invoice
    assert next(iter(xero.invoices.values()))["Status"] == "AUTHORISED"

    # A 5% line has no matching tax rate there: refused, with the reason.
    five = {**LINE, "tax_rate": "5"}
    other = approved_invoice(client, base, customer="Globex Ltd", lines=(five,))
    run()
    row = log(client, base, other["id"])
    assert row["sync_status"] == "FAILED" and "no tax rate of 5%" in row["last_error"]
    conn = client.get(f"{base}/accounting").json()["connection"]
    assert "1 record could not be sent" in conn["last_error"]

    # Refused records are retried by the next runs, then wait for a person.
    for _ in range(3):
        client.post(f"{base}/accounting/sync")
        run()
    row = log(client, base, other["id"])
    assert row["sync_status"] == "FAILED" and row["attempts"] == 3

    # Someone adds the rate in Xero and presses Retry.
    xero.tax_rates.append(
        {
            "TaxType": "OUTPUT5",
            "Name": "GST 5%",
            "EffectiveRate": "5.0000",
            "Status": "ACTIVE",
            "CanApplyToRevenue": True,
            "CanApplyToExpenses": False,
        }
    )
    retried = client.post(f"{base}/accounting/records/{row['id']}/retry")
    assert retried.json()["sync_status"] == "PENDING"
    run()
    row = log(client, base, other["id"])
    assert row["sync_status"] == "SYNCED" and row["last_error"] is None
    assert len(xero.invoices) == 2


def test_outages_retry_and_revoked_access_stops(client, base, org, xero, run, db):
    connect(client, org)
    turn_on(client, base)
    xero.fail_next = 503  # the first data call of the run
    inv = approved_invoice(client, base)
    run()
    assert xero.invoices == {}
    assert "unavailable" in client.get(f"{base}/accounting").json()["connection"]["last_error"]

    run()  # the job's own retry
    assert log(client, base, inv["id"])["sync_status"] == "SYNCED"

    # Access is revoked in Xero: the refresh is refused, the connection waits for a person.
    xero.expire_access_token()
    xero.refresh_refused = True

    async def expire(session):
        await session.execute(update(AccountingConnection).values(access_expires_at=utc_now()))

    db(expire)
    approved_invoice(client, base, customer="Globex Ltd")
    run()
    conn = client.get(f"{base}/accounting").json()["connection"]
    assert conn["status"] == "ERROR" and "refused the sign-in" in conn["last_error"]
    assert client.post(f"{base}/accounting/sync").status_code == 409


def test_disconnect_forgets_the_tokens(client, base, org, xero):
    connect(client, org)
    assert client.delete(f"{base}/accounting").status_code == 204
    assert xero.deleted_connections == ["conn-1"] and xero.revoked
    assert client.get(f"{base}/accounting").json()["connection"] is None
