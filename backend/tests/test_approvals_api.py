"""Approval workflow end to end: HTTP → services → (fake) Google Sheets → job worker."""

import pytest
from sqlalchemy import update

from app.db.base import utc_now
from app.db.models import Job
from app.storage.codec import header_keys
from tests.support import API, setup_org, sign_in

LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)  # ada, owner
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


def as_ada(client, google):
    sign_in(client, google)


def as_bob(client, google):
    sign_in(client, google, sub="sub-bob", email="bob@example.com")


def make_due(db):
    """Run the delayed backup jobs now."""

    async def go(session):
        await session.execute(update(Job).values(run_after=utc_now()))

    db(go)


def draft_invoice(client, base) -> dict:
    customer = client.post(f"{base}/customers", json={"name": "Acme Pvt Ltd"}).json()
    body = {"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [LINE]}
    res = client.post(f"{base}/invoices", json=body)
    assert res.status_code == 201, res.text
    return res.json()


def test_four_eyes_review_and_approval(client, google, base, org, sheet, jobs, db):
    # The owner requires a second person, and invites an admin to be it.
    version = client.get(base).json()["version"]
    policy = client.patch(base, json={"self_approval": False, "version": version})
    assert policy.status_code == 200 and policy.json()["self_approval"] is False
    invite = client.post(f"{base}/invitations", json={"email": "Bob@Example.com", "role": "ADMIN"})
    assert invite.status_code == 201 and invite.json()["email"] == "bob@example.com"

    inv = draft_invoice(client, base)
    own = client.post(f"{base}/invoices/{inv['id']}/actions/approve", json={"version": 1})
    assert own.status_code == 403 and "someone else" in own.json()["error"]["message"]

    submitted = client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    assert submitted.json()["status"] == "PENDING_APPROVAL"
    direct = client.post(f"{base}/invoices/{inv['id']}/actions/approve", json={"version": 2})
    assert direct.status_code == 403

    # Bob joins at his first sign-in, and finds the request waiting.
    as_bob(client, google)
    assert [m["role"] for m in client.get(f"{base}/members").json()] == ["OWNER", "ADMIN"]
    (item,) = client.get(f"{base}/approvals", params={"group": "open"}).json()
    assert (item["status"], item["counterparty"], item["total"], item["currency"]) == (
        "PENDING_APPROVAL",
        "Acme Pvt Ltd",
        "3540",
        "INR",
    )
    assert item["proposed_by"] == "user:ada@example.com" and item["entity_version"] == 2

    detail = client.get(f"{base}/approvals/{item['id']}").json()
    assert detail["invoice"]["status"] == "PENDING_APPROVAL" and not detail["changed"]
    assert detail["allowed"] == {
        "approve": True,
        "reject": True,
        "withdraw": True,
        "retry": False,
        "reason": None,
    }
    assert detail["missing"][0].startswith("Customer email") and detail["document"] is None
    assert [h["status"] for h in detail["history"]] == ["PENDING_APPROVAL"]

    stale = client.post(f"{base}/approvals/{item['id']}/approve", json={"version": 0})
    assert stale.status_code == 409
    done = client.post(f"{base}/approvals/{item['id']}/approve", json={"version": 1}).json()
    assert done["status"] == "COMPLETED" and done["decided_by"] == "user:bob@example.com"
    assert done["invoice"]["status"] == "APPROVED"
    assert [h["status"] for h in done["history"]] == [
        "PENDING_APPROVAL",
        "APPROVED",
        "EXECUTING",
        "COMPLETED",
    ]

    # The spreadsheet holds the request, and the backup job finds nothing to do.
    (row,) = sheet("Approvals")
    assert (row["status"], row["decided_by"], row["entity_version"]) == (
        "COMPLETED",
        "user:bob@example.com",
        "2",
    )
    make_due(db)
    # The backup execution, the submitted / decided notices, the accounting
    # sync (nothing is connected, so they send nothing) and a Drive folder pass.
    assert jobs() == 5
    assert client.get(f"{base}/invoices/{inv['id']}").json()["version"] == 3


def test_reject_needs_a_reason_and_reopens_the_draft(client, base):
    inv = draft_invoice(client, base)
    client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    (item,) = client.get(f"{base}/approvals", params={"entity_id": inv["id"]}).json()

    empty = client.post(f"{base}/approvals/{item['id']}/reject", json={"version": 1, "reason": ""})
    assert empty.status_code == 422
    res = client.post(
        f"{base}/approvals/{item['id']}/reject", json={"version": 1, "reason": "Wrong rate"}
    ).json()
    assert (res["status"], res["reason"], res["invoice"]["status"]) == (
        "REJECTED",
        "Wrong rate",
        "DRAFT",
    )
    assert client.get(f"{base}/approvals", params={"group": "open"}).json() == []
    assert len(client.get(f"{base}/approvals", params={"group": "closed"}).json()) == 1


def test_failed_execution_is_retried_by_the_backup_job(client, base, google_apis, jobs, db):
    inv = draft_invoice(client, base)
    client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    (item,) = client.get(f"{base}/approvals").json()

    # Sheets refuses every attempt to write the invoice (retries included).
    google_apis.fail("PUT", "values/'Invoices'!", status=503, times=5)
    failed = client.post(f"{base}/approvals/{item['id']}/approve", json={"version": 1}).json()
    assert failed["status"] == "EXECUTION_FAILED" and failed["attempts"] == 1
    assert failed["execution_error"] and failed["allowed"]["retry"] is True
    assert failed["invoice"]["status"] == "PENDING_APPROVAL"
    assert [i["id"] for i in client.get(f"{base}/approvals?group=execution").json()] == [item["id"]]

    make_due(db)
    assert jobs() == 5  # backup execution, two notices, accounting sync, drive pass
    done = client.get(f"{base}/approvals/{item['id']}").json()
    assert (done["status"], done["attempts"]) == ("COMPLETED", 2)
    assert done["invoice"]["status"] == "APPROVED"


def test_expense_approval_and_withdrawal(client, base):
    body = {
        "expense_date": "2026-12-01",
        "category": "Software and subscriptions",
        "lines": [{"description": "Licence", "unit_price": "100"}],
    }
    exp = client.post(f"{base}/expenses", json=body).json()
    client.post(f"{base}/expenses/{exp['id']}/actions/submit", json={"version": 1})
    (item,) = client.get(f"{base}/approvals").json()
    assert (
        item["summary"] == "Expense Software and subscriptions · no vendor"
        and item["entity"] == "expense"
    )
    detail = client.get(f"{base}/approvals/{item['id']}").json()
    assert detail["expense"]["status"] == "PENDING_APPROVAL"
    assert detail["missing"] == ["Vendor.", "Receipt or bill (no document attached)."]

    withdrawn = client.post(f"{base}/approvals/{item['id']}/withdraw", json={"version": 1}).json()
    assert withdrawn["status"] == "WITHDRAWN" and withdrawn["expense"]["status"] == "DRAFT"

    approved = client.post(f"{base}/expenses/{exp['id']}/actions/approve", json={"version": 3})
    assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"


def test_members_see_but_cannot_decide(client, google, base, org):
    client.post(f"{base}/invitations", json={"email": "max@example.com"})  # MEMBER
    inv = draft_invoice(client, base)
    sign_in(client, google, sub="sub-max", email="max@example.com")
    client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    (item,) = client.get(f"{base}/approvals").json()
    detail = client.get(f"{base}/approvals/{item['id']}").json()
    assert detail["allowed"]["approve"] is False and detail["allowed"]["withdraw"] is True
    assert detail["allowed"]["reason"] == "Only owners and admins approve."
    res = client.post(f"{base}/approvals/{item['id']}/approve", json={"version": 1})
    assert res.status_code == 403
