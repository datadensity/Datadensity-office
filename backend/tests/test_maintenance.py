"""Reliability (plan §11): background job monitoring and retry, spreadsheet
backups and restore, scheduled integrity checks, housekeeping."""

import json
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from app.db.base import utc_now
from app.db.models import (
    IntegrityReport,
    Job,
    JobStatus,
    Organization,
    SpreadsheetBackup,
    UserSession,
)
from app.finance.consistency import Books, check_consistency
from app.models.contacts import Customer
from app.models.invoices import Invoice
from app.models.lines import InvoiceItem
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


def live_id(client, base) -> str:
    """The live spreadsheet's id (backups add more spreadsheets to the fake)."""
    url = next(o for o in client.get(f"{API}/organizations").json() if base.endswith(o["id"]))
    return url["spreadsheet_url"].rsplit("/", 1)[1]


def invoice(client, base, customer_name: str) -> dict:
    customer = client.post(f"{base}/customers", json={"name": customer_name}).json()
    body = {"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [LINE]}
    res = client.post(f"{base}/invoices", json=body)
    assert res.status_code == 201, res.text
    return res.json()


def invite_and_switch(client, google, base, role: str, who: str) -> None:
    client.post(f"{base}/invitations", json={"email": f"{who}@example.com", "role": role})
    sign_in(client, google, sub=f"sub-{who}", email=f"{who}@example.com")


# --- Backups and restore ------------------------------------------------------------------


def test_backup_and_restore(client, google, google_apis, base):
    kept = invoice(client, base, "Acme Pvt Ltd")
    original = live_id(client, base)

    made = client.post(f"{base}/backups")
    assert made.status_code == 201, made.text
    backup = made.json()
    assert backup["kind"] == "MANUAL" and backup["name"].startswith(
        "Datadensity office backup — Acme Labs"
    )
    copy_id = backup["url"].rsplit("/", 1)[1]
    assert (
        google_apis.sheet(copy_id, "Invoices").rows == google_apis.sheet(original, "Invoices").rows
    )
    listed = client.get(f"{base}/backups").json()
    assert listed["automatic"] is True and [b["id"] for b in listed["backups"]] == [backup["id"]]
    assert listed["download_url"].endswith(f"/{original}/export?format=xlsx")

    later = invoice(client, base, "Globex")  # made after the backup
    restored = client.post(f"{base}/backups/{backup['id']}/restore")
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["state"] == "ready" and body["accounting_paused"] is False
    assert body["previous_backup"]["name"].endswith("before restore")

    new_id = live_id(client, base)
    assert new_id not in (original, copy_id)  # a fresh copy; the backup stays as it was
    ids = [i["id"] for i in client.get(f"{base}/invoices").json()]
    assert ids == [kept["id"]] and later["id"] not in ids
    assert google_apis.files[original]["name"].startswith(
        "Datadensity office Finance DB (replaced "
    )
    # The state just before the restore can itself be restored.
    before = body["previous_backup"]["url"].rsplit("/", 1)[1]
    assert len(google_apis.sheet(before, "Invoices").rows) == 3  # header + both invoices


def test_who_may_back_up_and_restore(client, google, base, org):
    backup = client.post(f"{base}/backups").json()
    invite_and_switch(client, google, base, "ADMIN", "bob")
    assert client.post(f"{base}/backups").status_code == 201  # admins may back up
    refused = client.post(f"{base}/backups/{backup['id']}/restore")
    assert refused.status_code == 403  # only the owner restores
    sign_in(client, google)
    client.post(f"{base}/invitations", json={"email": "cy@example.com", "role": "MEMBER"})
    sign_in(client, google, sub="sub-cy", email="cy@example.com")
    assert client.get(f"{base}/backups").status_code == 403
    assert client.get(f"{base}/jobs").status_code == 403


def test_a_binned_backup_cannot_be_restored(client, google_apis, base):
    backup = client.post(f"{base}/backups").json()
    google_apis.files[backup["url"].rsplit("/", 1)[1]]["trashed"] = True
    res = client.post(f"{base}/backups/{backup['id']}/restore")
    assert res.status_code == 409 and "no longer in Drive" in res.json()["error"]["message"]


def test_restore_pauses_accounting_sync(client, base, org, db):
    from app.db.models import AccountingConnection

    backup = client.post(f"{base}/backups").json()

    async def connect(session):
        session.add(
            AccountingConnection(
                organization_id=UUID(org["id"]),
                provider="xero",
                tenant_id="t",
                tenant_name="Acme Books",
                connection_id="c",
                status="ACTIVE",
                encrypted_refresh_token="x",
                settings=json.dumps({"enabled": True, "sales_account": "200"}),
            )
        )

    db(connect)
    assert client.post(f"{base}/backups/{backup['id']}/restore").json()["accounting_paused"] is True

    async def settings(session):
        return (await session.scalars(select(AccountingConnection))).one().settings

    assert json.loads(db(settings)) == {"enabled": False, "sales_account": "200"}


# --- Scheduled maintenance -----------------------------------------------------------------


def test_weekly_backups_daily_checks_and_retention(client, app, base, org, jobs, db, google_apis):
    poller = next(p for p in app.state.runtime.pollers() if type(p).__name__ == "MaintenancePoller")
    run = client.portal.call

    # A new organisation gets its daily check, but no backup of its empty sheet yet.
    assert run(poller.run_once) == {"backups": 0, "checks": 1}
    jobs()

    async def age_org(session):
        await session.execute(update(Organization).values(created_at=utc_now() - timedelta(days=8)))

    db(age_org)

    async def age_report(session):
        await session.execute(
            update(IntegrityReport).values(checked_at=utc_now() - timedelta(days=2))
        )

    db(age_report)
    assert run(poller.run_once) == {"backups": 1, "checks": 1}
    assert run(poller.run_once) == {"backups": 1, "checks": 1}  # the same jobs, not new ones
    assert jobs() == 3  # the backup, the check, and the hourly Drive folder pass
    assert run(poller.run_once) == {"backups": 0, "checks": 0}  # done for now
    (auto,) = client.get(f"{base}/backups").json()["backups"]
    assert auto["kind"] == "AUTOMATIC"
    report = client.get(f"{base}/integrity").json()
    assert report["checked_at"] and report["issue_count"] == 0 and report["error"] is None

    # A week on, another; only the newest 8 automatic backups are kept.
    async def age_backups(session):
        await session.execute(
            update(SpreadsheetBackup).values(created_at=utc_now() - timedelta(days=8))
        )

    for _ in range(9):
        db(age_backups)
        assert run(poller.run_once)["backups"] == 1
        jobs()
    listed = client.get(f"{base}/backups").json()["backups"]
    assert len(listed) == 8

    async def removed(session):
        return list(
            await session.scalars(
                select(SpreadsheetBackup).where(SpreadsheetBackup.removed_at.is_not(None))
            )
        )

    gone = db(removed)  # 10 automatic backups made, the oldest 2 binned
    assert len(gone) == 2 and all(google_apis.files[b.file_id]["trashed"] for b in gone)

    # Turned off: no more automatic backups.
    version = client.get(base).json()["version"]
    assert (
        client.patch(base, json={"automatic_backups": False, "version": version}).status_code == 200
    )
    db(age_backups)
    assert run(poller.run_once)["backups"] == 0


# --- Integrity ------------------------------------------------------------------------------


def test_integrity_check_finds_broken_references_and_totals(client, base, google_apis):
    inv = invoice(client, base, "Acme Pvt Ltd")
    clean = client.post(f"{base}/integrity").json()
    assert clean["issue_count"] == 0, clean

    sid = live_id(client, base)
    customers = google_apis.sheet(sid, "Customers")
    del customers.rows[1]  # someone deletes the customer row by hand
    found = client.post(f"{base}/integrity").json()
    problems = {(i["tab"], i["problem"]) for i in found["issues"]}
    assert ("Invoices", "Its customer does not exist") in problems
    assert any(i["record_id"] == inv["id"] for i in found["issues"])
    assert client.get(f"{base}/integrity").json()["issue_count"] == found["issue_count"]


def test_consistency_rules():
    org = uuid4()
    acme = Customer(organization_id=org, name="Acme", currency="INR")
    set_id = uuid4()
    inv = Invoice(
        organization_id=org,
        invoice_number="INV-1",
        customer_id=acme.id,
        issue_date="2026-12-01",
        due_date="2026-12-31",
        currency="INR",
        subtotal=Decimal("3000"),
        tax_total=Decimal("540"),
        total=Decimal("3540"),
        line_set_id=set_id,
    )
    line = InvoiceItem(
        organization_id=org,
        invoice_id=inv.id,
        line_set_id=set_id,
        position=1,
        description="Consulting",
        quantity=Decimal(2),
        unit_price=Decimal(1500),
        tax_rate=Decimal(18),
        line_subtotal=Decimal("3000.00"),
        line_tax=Decimal("540.00"),
        line_total=Decimal("3540.00"),
    )

    def books(**changes) -> Books:
        parts = {
            "customers": [acme],
            "vendors": [],
            "invoices": [inv],
            "invoice_items": [line],
            "expenses": [],
            "expense_items": [],
            "documents": [],
            "approvals": [],
            "accounting": [],
        }
        return Books(**(parts | changes))

    assert check_consistency(books()) == []
    wrong_total = inv.model_copy(update={"total": Decimal("3541")})
    assert [i.problem for i in check_consistency(books(invoices=[wrong_total]))] == [
        "Total is not subtotal plus tax"
    ]
    no_lines = check_consistency(books(invoice_items=[]))
    assert [i.problem for i in no_lines] == ["Has no lines"]
    orphan = check_consistency(books(invoices=[], customers=[]))
    assert [(i.tab, i.problem) for i in orphan] == [
        ("InvoiceItems", "Line of an invoice that does not exist")
    ]
    old_set = line.model_copy(update={"line_set_id": uuid4(), "line_total": Decimal(1)})
    assert check_consistency(books(invoice_items=[line, old_set])) == []  # superseded lines


# --- Background jobs -------------------------------------------------------------------------


def test_failed_jobs_are_listed_and_can_be_retried(client, app, base, org, jobs, db):
    queue = app.state.job_queue
    job_id = client.portal.call(
        lambda: queue.enqueue(
            "integrity_check", {"organization_id": str(uuid4())}, organization_id=UUID(org["id"])
        )
    )
    jobs()  # the organisation in the payload does not exist: fails for good

    listed = client.get(f"{base}/jobs").json()
    (failed,) = listed["failed"]
    assert (failed["id"], failed["label"]) == (str(job_id), "Check the spreadsheet")
    assert "no spreadsheet" in failed["error"]
    assert listed["summary"]["failed_recently"] == 1 and listed["summary"]["status"] == "ok"

    assert client.post(f"{base}/jobs/{job_id}/retry").status_code == 202
    assert client.post(f"{base}/jobs/{job_id}/retry").status_code == 409  # already waiting

    async def status(session):
        return (await session.get(Job, job_id)).status

    assert db(status) == JobStatus.QUEUED
    other = client.post(f"{base}/jobs/{uuid4()}/retry")
    assert other.status_code == 409


def test_jobs_health_for_uptime_monitors(client, app, db):
    ok = client.get(f"{API}/health/jobs")
    assert ok.status_code == 200 and ok.json()["status"] == "ok"
    client.portal.call(lambda: app.state.job_queue.enqueue("x", {}))

    async def stall(session):
        await session.execute(update(Job).values(run_after=utc_now() - timedelta(minutes=30)))

    db(stall)
    behind = client.get(f"{API}/health/jobs")
    assert behind.status_code == 503 and behind.json()["status"] == "behind"


def test_housekeeping_removes_what_is_no_longer_needed(client, google, app, db):
    sign_in(client, google)
    poller = next(p for p in app.state.runtime.pollers() if type(p).__name__ == "MaintenancePoller")
    housekeeping = poller._housekeeping

    async def age(session):
        await session.execute(
            update(UserSession).values(last_seen_at=utc_now() - timedelta(days=4))
        )
        session.add(
            Job(kind="x", status=JobStatus.SUCCEEDED, finished_at=utc_now() - timedelta(days=15))
        )
        session.add(Job(kind="y", status=JobStatus.SUCCEEDED, finished_at=utc_now()))

    db(age)
    removed = client.portal.call(housekeeping.run_once)
    assert removed["sessions"] == 1 and removed["jobs"] == 1
    assert client.get(f"{API}/auth/me").status_code == 401

    async def remaining(session):
        return [j.kind for j in await session.scalars(select(Job))]

    assert db(remaining) == ["y"]
