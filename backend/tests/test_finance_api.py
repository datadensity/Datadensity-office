"""Finance API end to end: HTTP → services → SheetsRepository → (fake) Google Sheets."""

import pytest

from app.storage.codec import header_keys
from tests.support import API, setup_org, sign_in

LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}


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


def new_customer(client, base, **fields):
    res = client.post(f"{base}/customers", json={"name": "Acme Pvt Ltd"} | fields)
    assert res.status_code == 201, res.text
    return res.json()


def new_invoice(client, base, customer_id, headers=None, **fields):
    body = {"customer_id": customer_id, "issue_date": "2026-12-01", "lines": [LINE]} | fields
    res = client.post(f"{base}/invoices", json=body, headers=headers or {})
    assert res.status_code == 201, res.text
    return res.json()


def test_customer_crud_duplicates_and_archive(client, base, sheet):
    acme = new_customer(client, base, email="ap@acme.test", currency="usd")
    assert acme["currency"] == "USD" and acme["status"] == "ACTIVE"
    assert sheet("Customers")[0]["name"] == "Acme Pvt Ltd"

    dup = client.post(f"{base}/customers", json={"name": "ACME LTD"})
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "possible_duplicate"
    assert dup.json()["error"]["details"]["matches"][0]["reasons"] == ["name"]
    assert (
        client.post(f"{base}/customers?allow_duplicate=true", json={"name": "ACME LTD"}).status_code
        == 201
    )

    match = client.get(f"{base}/customers/match", params={"name": "acme", "email": "AP@acme.test"})
    assert [m["reasons"] for m in match.json()][0] == ["email", "name"]

    updated = client.put(
        f"{base}/customers/{acme['id']}",
        params={"allow_duplicate": "true"},
        json={"name": "Acme Pvt Ltd", "phone": "+91 98", "version": 1},
    )
    assert updated.status_code == 200 and updated.json()["version"] == 2

    stale = client.put(f"{base}/customers/{acme['id']}", json={"name": "X", "version": 1})
    assert stale.status_code == 409

    archived = client.post(f"{base}/customers/{acme['id']}/archive", json={"version": 2})
    assert archived.json()["status"] == "ARCHIVED"
    assert [c["name"] for c in client.get(f"{base}/customers").json()] == ["ACME LTD"]
    assert len(client.get(f"{base}/customers", params={"include_archived": "true"}).json()) == 2


def test_input_validation(client, base):
    bad = [
        {"name": ""},
        {"name": "A", "email": "not-an-email"},
        {"name": "A", "currency": "XYZ"},
        {"name": "A", "payment_terms_days": -1},
        {"name": "A", "unexpected": True},
    ]
    for body in bad:
        assert client.post(f"{base}/customers", json=body).status_code == 422, body
    # Blank optional fields are treated as absent, not as invalid.
    assert client.post(f"{base}/customers", json={"name": "Blank", "email": ""}).status_code == 201


def test_invoice_lifecycle_through_the_spreadsheet(client, base, sheet):
    customer = new_customer(client, base)
    key = {"Idempotency-Key": "form-1"}
    inv = new_invoice(client, base, customer["id"], headers=key)
    assert new_invoice(client, base, customer["id"], headers=key)["id"] == inv["id"]

    assert inv["invoice_number"] == "INV-00001"
    assert (inv["subtotal"], inv["tax_total"], inv["total"]) == ("3000.00", "540.00", "3540.00")
    assert inv["currency"] == "INR" and inv["due_date"] == "2026-12-31"
    assert inv["customer"]["name"] == "Acme Pvt Ltd"
    assert sheet("Invoices")[0]["total"] == "3540.00"
    assert len(sheet("InvoiceItems")) == 1

    # Edit the draft: new lines replace the old ones in the sheet.
    edited = client.put(
        f"{base}/invoices/{inv['id']}",
        json={
            "customer_id": customer["id"],
            "issue_date": "2026-12-01",
            "lines": [LINE, {"description": "Hosting", "unit_price": "100"}],
            "version": 1,
        },
    ).json()
    assert edited["total"] == "3640.00" and len(edited["lines"]) == 2
    items = sheet("InvoiceItems")
    assert len(items) == 2 and {i["line_set_id"] for i in items} == {
        sheet("Invoices")[0]["line_set_id"]
    }

    detail = client.get(f"{base}/invoices/{inv['id']}").json()
    assert [line["description"] for line in detail["lines"]] == ["Consulting", "Hosting"]
    assert client.get(f"{base}/invoices").json()[0]["lines"] is None  # lists stay light

    v = edited["version"]
    for action in ("submit", "approve", "mark_sent"):
        res = client.post(f"{base}/invoices/{inv['id']}/actions/{action}", json={"version": v})
        assert res.status_code == 200, res.text
        v = res.json()["version"]
    assert res.json()["status"] == "SENT"

    paid = client.post(
        f"{base}/invoices/{inv['id']}/payments", json={"amount": "3640", "version": v}
    ).json()
    assert paid["status"] == "PAID" and paid["balance_due"] == "0.00"

    bad_action = client.post(f"{base}/invoices/{inv['id']}/actions/cancel", json={"version": 6})
    assert bad_action.json()["error"]["code"] == "invalid_transition"

    history = client.get(f"{base}/customers/{customer['id']}/history").json()
    assert history["totals"] == [
        {"currency": "INR", "invoiced": "3640.00", "paid": "3640", "outstanding": "0"}
    ]

    # Audit trail: header events recorded, line rows not (their header's event covers them).
    # Submit + approve went through an approval request (created, approved, executing, done).
    audit = sheet("AuditLog")
    assert {a["entity"] for a in audit} == {"Customers", "Invoices", "Approvals"}
    assert [a["action"] for a in audit if a["entity"] == "Approvals"] == ["create"] + ["update"] * 3
    assert [a["action"] for a in audit if a["entity"] == "Invoices"] == ["create"] + ["update"] * 5
    assert all(a["actor"] == "user:ada@example.com" for a in audit)


def test_invoice_number_must_be_unique(client, base):
    c = new_customer(client, base)
    new_invoice(client, base, c["id"], invoice_number="2026/1")
    dup = client.post(
        f"{base}/invoices",
        json={
            "customer_id": c["id"],
            "issue_date": "2026-12-01",
            "lines": [LINE],
            "invoice_number": " 2026/1 ",
        },
    )
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "duplicate_invoice_number"


def test_expenses_and_vendor_history(client, base, sheet):
    vendor = client.post(f"{base}/vendors", json={"name": "Cloudy", "currency": "USD"}).json()
    body = {
        "vendor_id": vendor["id"],
        "expense_date": "2026-12-05",
        "category": "Software and subscriptions",
        "reference": "BILL-7",
        "lines": [{"description": "Licence", "unit_price": "49.99"}],
    }
    first = client.post(f"{base}/expenses", json=body)
    assert first.status_code == 201 and first.json()["currency"] == "USD"
    assert first.json()["total"] == "49.99"

    again = client.post(f"{base}/expenses", json=body)
    assert again.status_code == 409 and again.json()["error"]["code"] == "possible_duplicate"

    assert client.post(f"{base}/expenses", json=body | {"category": "Snacks"}).status_code == 422

    listed = client.get(f"{base}/expenses", params={"q": "cloudy"}).json()
    assert [e["vendor"]["name"] for e in listed] == ["Cloudy"]
    assert client.get(f"{base}/expenses", params={"date_from": "2026-12-06"}).json() == []

    history = client.get(f"{base}/vendors/{vendor['id']}/history").json()
    assert history["totals"] == [{"currency": "USD", "total": "49.99", "unpaid": "49.99"}]
    assert sheet("ExpenseItems")[0]["line_total"] == "49.99"


def test_summary_and_reference(client, base, org):
    c = new_customer(client, base)
    new_invoice(client, base, c["id"])
    summary = client.get(f"{base}/finance/summary").json()
    assert summary["draft_invoices"] == 1 and summary["customers"] == 1
    assert (summary["invoices"], summary["expenses"]) == (1, 0)
    assert summary["currencies"][0]["currency"] == "INR"

    ref = client.get(f"{API}/reference/finance").json()
    assert {"code": "JPY", "minor_units": 0} in ref["currencies"]
    assert "Travel" in ref["expense_categories"]


def test_finance_needs_a_spreadsheet_and_membership(client, google):
    org = setup_org(client, google)  # Drive connected, spreadsheet not created
    res = client.get(f"{API}/organizations/{org['id']}/customers")
    assert res.status_code == 409 and res.json()["error"]["code"] == "spreadsheet_missing"

    sign_in(client, google, sub="sub-eve", email="eve@example.com")
    assert client.get(f"{API}/organizations/{org['id']}/customers").status_code == 404


def test_old_spreadsheet_asks_for_repair_then_works(client, base, google_apis):
    (sid,) = google_apis.spreadsheets
    invoices = google_apis.sheet(sid, "Invoices")
    invoices.rows[0] = [h for h in invoices.rows[0] if h != "Line set ID"]  # a schema-1 sheet

    res = client.get(f"{base}/invoices")
    assert res.status_code == 409 and res.json()["error"]["code"] == "spreadsheet_needs_repair"
    assert client.post(f"{base}/spreadsheet").json()["state"] == "ready"
    assert client.get(f"{base}/invoices").status_code == 200


def test_pruning_old_lines_survives_an_ambiguous_delete(client, base, sheet, google_apis):
    """A delete that Google applied but reported as failed must not be retried
    blindly: the retry re-reads the sheet and deletes nothing more."""
    c = new_customer(client, base)
    keep = new_invoice(client, base, c["id"])  # its line must survive
    inv = new_invoice(client, base, c["id"])
    google_apis.fail("POST", ":batchUpdate", status=503, after_apply=True)
    res = client.put(
        f"{base}/invoices/{inv['id']}",
        json={"customer_id": c["id"], "issue_date": "2026-12-01", "lines": [LINE], "version": 1},
    )
    assert res.status_code == 200
    items = sheet("InvoiceItems")
    assert sorted(i["invoice_id"] for i in items) == sorted([keep["id"], inv["id"]])
    assert (
        client.get(f"{base}/invoices/{keep['id']}").json()["lines"][0]["description"]
        == "Consulting"
    )


def test_create_after_a_session_touch_does_not_lock_sqlite(client, base, db):
    """Regression: the request's session refresh (last_seen_at, every 5 minutes)
    held SQLite's write lock until the response, so the idempotency key, saved on
    its own connection, waited and failed with "database is locked" (a 500)."""
    from datetime import timedelta

    from sqlalchemy import update

    from app.db.base import utc_now
    from app.db.models import UserSession

    async def age_sessions(session):
        await session.execute(
            update(UserSession).values(last_seen_at=utc_now() - timedelta(minutes=6))
        )

    db(age_sessions)
    customer = new_customer(client, base)
    db(age_sessions)
    new_invoice(client, base, customer["id"], headers={"Idempotency-Key": "touch-1"})
