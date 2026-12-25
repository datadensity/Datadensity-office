"""Salary and offboarding (HR part 3, D-050)."""

import email
from datetime import date, datetime, timedelta
from email import policy
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update

from app.db.base import utc_now
from app.db.models import Job
from app.hr import exits, relieving_letter
from app.models.employees import ExitReason
from tests.support import API, setup_org
from tests.test_employees import connect_gmail, rows
from tests.test_reimbursements import PORTAL, claim, onboard, sign_in

TZ = ZoneInfo("Asia/Kolkata")  # the test organisation's


def today() -> date:
    return datetime.now(TZ).date()


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


def record_exit(client, base, employee_id, last_day: date, **changes):
    current = client.get(f"{base}/employees/{employee_id}").json()
    body = {
        "version": current["version"],
        "reason": "RESIGNED",
        "last_working_day": last_day.isoformat(),
        "resignation_date": (today() - timedelta(days=30)).isoformat(),
        "note": "Moving to another city",
    }
    body.update(changes)
    return client.post(f"{base}/employees/{employee_id}/exit", json=body)


def subjects(google_apis, since: int = 0) -> list[str]:
    return [
        email.message_from_bytes(raw, policy=policy.default)["Subject"]
        for raw in google_apis.gmail_sent[since:]
    ]


def make_jobs_due(db) -> None:
    async def due(session):
        await session.execute(update(Job).values(run_after=utc_now() - timedelta(seconds=1)))

    db(due)


# --- Rules ---------------------------------------------------------------------------------


def test_exit_dates_and_letter_wording():
    last = date(2027, 3, 31)
    assert exits.portal_last_day(last) == date(2027, 6, 29)
    assert exits.relieving_time(last, "Asia/Kolkata").hour == 18
    ends = exits.access_ends_at(last, "Asia/Kolkata")
    assert ends.date() == date(2027, 6, 30) and ends.hour == 0
    assert exits.has_left(last, date(2027, 4, 1)) and not exits.has_left(last, last)

    now = date(2027, 3, 1)
    assert (
        exits.exit_problems(
            last_day=last, resignation_date=date(2027, 2, 1), joined_on=date(2026, 1, 1), today=now
        )
        == {}
    )
    before = exits.exit_problems(
        last_day=date(2025, 12, 31), resignation_date=None, joined_on=date(2026, 1, 1), today=now
    )
    assert "last_working_day" in before
    later = exits.exit_problems(
        last_day=last, resignation_date=date(2027, 3, 5), joined_on=None, today=now
    )
    assert "resignation_date" in later  # in the future
    too_far = exits.exit_problems(
        last_day=now + timedelta(days=200), resignation_date=None, joined_on=None, today=now
    )
    assert "last_working_day" in too_far

    details = relieving_letter.RelievingDetails(
        organization="Acme Labs",
        address=None,
        gstin=None,
        email=None,
        phone=None,
        employee_name="Ravi Kumar",
        employee_address=None,
        employee_code="ACM-0001",
        designation="Accountant",
        department="Finance",
        joined_on=date(2026, 1, 5),
        last_working_day=last,
        reason=ExitReason.RESIGNED,
        resignation_date=date(2027, 2, 28),
        issued_on=last,
        signatory_name="Ada Lovelace",
        signatory_title="Director",
    )
    assert "resignation dated 28 February 2027" in relieving_letter.opening(details)
    assert "close of business on 31 March 2027" in relieving_letter.opening(details)
    assert "from 05 January 2026 to 31 March 2027" in relieving_letter.tenure(details)
    assert "thank you" in relieving_letter.closing(details)
    let_go = details.__class__(**{**details.__dict__, "reason": ExitReason.TERMINATED})
    assert "resignation" not in relieving_letter.opening(let_go)
    assert "thank" not in relieving_letter.closing(let_go)
    assert relieving_letter.render(details).startswith(b"%PDF")


# --- Salary --------------------------------------------------------------------------------


def test_salary_is_set_by_the_manager_and_shown_to_the_employee(client, google, org, base):
    missing = client.post(f"{base}/employees", json={"name": "Asha", "designation": "Designer"})
    assert missing.status_code == 422
    silly = client.post(
        f"{base}/employees",
        json={"name": "Asha", "designation": "Designer", "monthly_gross": "-5", "email": "a@b.co"},
    )
    assert silly.status_code == 422

    employee_id, code = onboard(client, base)
    viewed = client.get(f"{base}/employees/{employee_id}").json()
    assert float(viewed["monthly_gross"]) == 40000
    letter = client.get(f"{base}/employees/{employee_id}/joining-letter")
    assert letter.content.startswith(b"%PDF")

    assert sign_in(client, code).status_code == 200
    me = client.get(f"{PORTAL}/me").json()
    assert float(me["monthly_gross"]) == 40000
    assert (me["has_left"], me["last_working_day"], me["has_relieving_letter"]) == (
        False,
        None,
        False,
    )


# --- Offboarding ---------------------------------------------------------------------------


def test_an_exit_waits_for_the_last_working_day_then_relieves(
    client, google, google_apis, org, base, jobs, db
):
    assert connect_gmail(client, google, org).headers["location"].endswith("connected=gmail")
    jobs()
    employee_id, code = onboard(client, base)
    jobs()  # the welcome email
    sent = len(google_apis.gmail_sent)

    # What an exit needs.
    future_resignation = record_exit(
        client,
        base,
        employee_id,
        today() + timedelta(days=20),
        resignation_date=(today() + timedelta(days=1)).isoformat(),
    )
    assert "resignation_date" in future_resignation.json()["error"]["details"]["fields"]

    # Leaving in 20 days: still working until then.
    leaving = record_exit(client, base, employee_id, today() + timedelta(days=20))
    assert leaving.status_code == 200, leaving.text
    e = leaving.json()
    assert e["status"] == "ACTIVE" and e["exit_reason"] == "RESIGNED"
    assert e["portal_access_ends_at"]
    jobs()
    assert client.get(f"{base}/employees/{employee_id}").json()["status"] == "ACTIVE"
    assert subjects(google_apis, sent) == []
    assert sign_in(client, code).status_code == 200
    assert claim(client, key="before").status_code == 201
    assert client.get(f"{PORTAL}/relieving-letter").status_code == 404
    preview = client.get(f"{base}/employees/{employee_id}/relieving-letter")
    assert preview.content.startswith(b"%PDF")

    # The day moves to yesterday: the relieving job runs now.
    moved = record_exit(client, base, employee_id, today() - timedelta(days=1))
    assert moved.status_code == 200, moved.text
    jobs()
    left = client.get(f"{base}/employees/{employee_id}").json()
    assert left["status"] == "EXITED" and left["relieving_status"] == "SENT"
    assert subjects(google_apis, sent) == ["Your relieving letter from Acme Labs"]
    message = email.message_from_bytes(google_apis.gmail_sent[-1], policy=policy.default)
    attached = [part.get_filename() for part in message.iter_attachments()]
    assert attached == [f"Relieving-letter-{code}.pdf"]
    sheet = {r["Employee code"]: r for r in rows(google_apis, "Employees")}
    assert sheet[code]["Status"] == "EXITED"
    assert sheet[code]["Exit reason"] == "RESIGNED"

    # The first job (20 days ahead) finds a different day and does nothing.
    make_jobs_due(db)
    jobs()
    assert len(subjects(google_apis, sent)) == 1

    # The portal is read-only now.
    me = client.get(f"{PORTAL}/me").json()
    assert me["has_left"] and me["has_relieving_letter"]
    assert me["portal_until"] == (today() - timedelta(days=1) + timedelta(days=90)).isoformat()
    assert client.get(f"{PORTAL}/relieving-letter").content.startswith(b"%PDF")
    assert claim(client, key="after").status_code == 403
    mine = client.get(f"{PORTAL}/reimbursements").json()
    assert len(mine) == 1
    late = client.post(f"{PORTAL}/reimbursements/{mine[0]['id']}/withdraw", json={"version": 1})
    assert late.status_code == 403
    # The waiting claim can still be decided by the owner.
    approve = client.post(
        f"{base}/reimbursements/{mine[0]['id']}/approve", json={"version": mine[0]["version"]}
    )
    assert approve.status_code == 200, approve.text

    # Once left, the exit can't be undone or recorded again; the letter can be resent.
    version = client.get(f"{base}/employees/{employee_id}").json()["version"]
    undo = client.post(f"{base}/employees/{employee_id}/exit/cancel", json={"version": version})
    assert undo.status_code == 422
    assert record_exit(client, base, employee_id, today()).status_code == 422
    resent = client.post(f"{base}/employees/{employee_id}/relieving")
    assert resent.status_code == 200 and resent.json()["relieving_status"] == "PENDING"
    jobs()
    relieving = [s for s in subjects(google_apis, sent) if "relieving" in s]
    assert relieving == ["Your relieving letter from Acme Labs"] * 2


def test_an_exit_can_be_cancelled_while_they_are_leaving(client, google, org, base, jobs, db):
    employee_id, _ = onboard(client, base)
    made = record_exit(client, base, employee_id, today() + timedelta(days=5))
    assert made.status_code == 200, made.text
    cancelled = client.post(
        f"{base}/employees/{employee_id}/exit/cancel", json={"version": made.json()["version"]}
    )
    assert cancelled.status_code == 200, cancelled.text
    e = cancelled.json()
    assert (e["last_working_day"], e["exit_reason"], e["portal_access_ends_at"]) == (
        None,
        None,
        None,
    )
    make_jobs_due(db)
    jobs()  # the old relieving job finds no exit
    assert client.get(f"{base}/employees/{employee_id}").json()["status"] == "ACTIVE"


def test_portal_access_ends_90_days_after_the_last_day(client, google, org, base, jobs):
    employee_id, code = onboard(client, base)
    assert sign_in(client, code).status_code == 200  # a session from before
    long_ago = record_exit(
        client,
        base,
        employee_id,
        today() - timedelta(days=95),
        reason="CONTRACT_ENDED",
        resignation_date=None,
    )
    assert long_ago.status_code == 200, long_ago.text
    assert long_ago.json()["resignation_date"] is None

    assert client.get(f"{PORTAL}/me").status_code == 401  # the old session is over
    right = sign_in(client, code)
    wrong = sign_in(client, code, "135792")
    assert right.status_code == wrong.status_code == 401
    assert "ended" in right.json()["error"]["message"]
    assert "ended" not in wrong.json()["error"]["message"]  # a guesser learns nothing
    reset = client.post(f"{base}/employees/{employee_id}/pin-reset")
    assert reset.status_code == 422
