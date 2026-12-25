"""Employee portal and reimbursements (HR part 2, D-049)."""

import email
import json
from datetime import date, timedelta
from email import policy

import pytest

from app.services.hr.portal import lock_for
from app.services.hr.reimbursements import next_claim_number
from tests.support import API, setup_org
from tests.test_employees import connect_gmail, files, form, jpeg, rows, token_of

PORTAL = f"{API}/portal"
PIN = "482916"


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


def onboard(client, base, name="Ravi Kumar", email_="ravi@example.org", phone="98765 43210"):
    made = client.post(
        f"{base}/employees",
        json={"name": name, "designation": "Accountant", "monthly_gross": "40000", "email": email_},
        headers={"Idempotency-Key": f"emp-{name}"},
    ).json()
    token = token_of(made["link"]["url"])
    info = client.get(f"{API}/join/{token}").json()
    done = client.post(
        f"{API}/join/{token}",
        data={
            "data": json.dumps(
                form(
                    info["policies_version"],
                    email=email_,
                    phone=phone,
                    emergency_contact_phone="91234 56780",
                )
            )
        },
        files=files(),
    )
    assert done.status_code == 200, done.text
    return made["employee"]["id"], done.json()["employee_code"]


def sign_in(client, code, pin=PIN):
    return client.post(f"{PORTAL}/session", json={"code": code, "pin": pin})


def claim(client, key="c1", receipt=True, **changes):
    data = {
        "expense_date": (date.today() - timedelta(days=2)).isoformat(),
        "category": "Local conveyance",
        "description": "Cab to the client's office and back",
        "amount": "1250.50",
    }
    data.update(changes)
    return client.post(
        f"{PORTAL}/reimbursements",
        data={"data": json.dumps(data)},
        files={"receipt": ("cab.jpg", jpeg(), "image/jpeg")} if receipt else None,
        headers={"Idempotency-Key": key},
    )


# --- Rules ---------------------------------------------------------------------------------


def test_lockout_grows_and_claim_numbers_count_up():
    assert [lock_for(n) for n in (1, 4, 6, 9)] == [None] * 4
    assert lock_for(5) == timedelta(minutes=15)
    assert lock_for(10) == timedelta(hours=1)
    assert lock_for(15) == lock_for(20) == timedelta(days=1)
    assert next_claim_number([]) == "RMB-0001"
    assert next_claim_number(["RMB-0009", "RMB-0002", "junk"]) == "RMB-0010"


# --- Signing in ----------------------------------------------------------------------------


def test_sign_in_with_code_and_pin(client, google, org, base):
    _, code = onboard(client, base)

    # A wrong PIN and an unknown code get the same answer.
    wrong = sign_in(client, code, "135792")
    unknown = sign_in(client, "ZZZ-0001")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]

    # The code can be typed loosely.
    ok = sign_in(client, " " + code.lower().replace("-000", "-"))
    assert ok.status_code == 200, ok.text
    cookie = next(c for c in client.cookies.jar if c.name == "lp_portal")
    assert cookie.path == "/api/v1/portal"  # never sent to the rest of the API
    me = client.get(f"{PORTAL}/me").json()
    assert (me["name"], me["employee_code"], me["bank_account_last4"]) == (
        "Ravi Kumar",
        code,
        "6789",
    )
    assert client.get(f"{PORTAL}/id-card").headers["content-type"] == "image/png"
    assert client.get(f"{PORTAL}/joining-letter").content.startswith(b"%PDF")

    # The portal session is no way into the app.
    client.cookies.delete("lp_session")
    assert client.get(f"{API}/organizations").status_code == 401
    assert client.get(f"{base}/employees").status_code == 401

    # Signing out ends it.
    assert client.delete(f"{PORTAL}/session").status_code == 204
    assert client.get(f"{PORTAL}/me").status_code == 401


def test_wrong_pins_lock_the_code_until_a_reset_link(client, google, org, base):
    employee_id, code = onboard(client, base)
    for _ in range(5):
        assert sign_in(client, code, "135792").status_code == 401
    locked = sign_in(client, code)  # even the right PIN
    assert locked.status_code == 423 and locked.json()["error"]["code"] == "portal_locked"
    assert client.get(f"{base}/employees/{employee_id}").json()["portal_locked_until"]

    link = client.post(f"{base}/employees/{employee_id}/pin-reset")
    assert link.status_code == 200, link.text
    token = link.json()["url"].rsplit("/portal/reset/", 1)[1]
    info = client.get(f"{PORTAL}/pin-reset/{token}").json()
    assert (info["name"], info["employee_code"]) == ("Ravi Kumar", code)
    assert client.post(f"{PORTAL}/pin-reset/{token}", json={"pin": "111111"}).status_code == 422
    assert client.post(f"{PORTAL}/pin-reset/{token}", json={"pin": "740263"}).status_code == 200
    # Used once.
    assert client.get(f"{PORTAL}/pin-reset/{token}").json()["error"]["code"] == "invalid_link"

    assert sign_in(client, code, PIN).status_code == 401  # the old PIN is gone
    assert sign_in(client, code, "740263").status_code == 200


def test_changing_the_pin_signs_out_other_devices(client, google, org, base):
    _, code = onboard(client, base)
    assert sign_in(client, code).status_code == 200
    first = next(c.value for c in client.cookies.jar if c.name == "lp_portal")
    assert sign_in(client, code).status_code == 200
    second = next(c.value for c in client.cookies.jar if c.name == "lp_portal")

    wrong = client.post(f"{PORTAL}/pin", json={"current_pin": "135792", "new_pin": "740263"})
    assert wrong.status_code == 401
    changed = client.post(f"{PORTAL}/pin", json={"current_pin": PIN, "new_pin": "740263"})
    assert changed.status_code == 204, changed.text

    assert client.get(f"{PORTAL}/me").status_code == 200  # this device stays signed in
    client.cookies.clear()
    client.cookies.set("lp_portal", first)
    assert client.get(f"{PORTAL}/me").status_code == 401  # the other one is out
    assert first != second


# --- Claims -------------------------------------------------------------------------------


def test_claim_approve_and_pay(client, google, google_apis, org, base, jobs):
    assert connect_gmail(client, google, org).headers["location"].endswith("connected=gmail")
    jobs()
    hdfc = client.post(
        f"{base}/banking/accounts",
        json={"name": "HDFC Current", "kind": "BANK", "opening_balance": "100000"},
    ).json()
    _, code = onboard(client, base)
    jobs()  # the welcome email
    sent_before = len(google_apis.gmail_sent)
    assert sign_in(client, code).status_code == 200

    # What a claim needs: a receipt or the reason there is none; not in the future.
    no_reason = claim(client, key="x1", receipt=False)
    assert "no_receipt_reason" in no_reason.json()["error"]["details"]["fields"]
    future = claim(client, key="x2", expense_date=(date.today() + timedelta(days=1)).isoformat())
    assert "expense_date" in future.json()["error"]["details"]["fields"]
    huge = claim(client, key="x3", amount="5000000")
    assert huge.status_code == 422

    made = claim(client)
    assert made.status_code == 201, made.text
    mine = made.json()
    assert (mine["claim_number"], mine["status"], mine["amount"]) == (
        "RMB-0001",
        "SUBMITTED",
        "1250.50",
    )
    assert mine["has_receipt"]
    assert claim(client).json()["id"] == mine["id"]  # the same key: no second claim
    receipt = client.get(f"{PORTAL}/reimbursements/{mine['id']}/receipt")
    assert receipt.headers["content-type"] == "image/jpeg"
    without = claim(
        client, key="c2", receipt=False, no_receipt_reason="Auto driver had no bill book"
    )
    assert without.status_code == 201 and not without.json()["has_receipt"]

    # The owner sees it waiting, with a count in the sidebar.
    assert client.get(f"{base}/finance/attention").json()["reimbursements"] == 2
    waiting = client.get(f"{base}/reimbursements", params={"status": "SUBMITTED"}).json()
    assert [c["claim_number"] for c in waiting] == ["RMB-0002", "RMB-0001"]
    one = client.get(f"{base}/reimbursements/{mine['id']}").json()
    assert (one["employee_name"], one["expense_category"]) == ("Ravi Kumar", "Travel")
    assert client.get(f"{base}/reimbursements/{mine['id']}/receipt").status_code == 200

    # Approving books it as an approved expense, once.
    approved = client.post(
        f"{base}/reimbursements/{mine['id']}/approve",
        json={"version": one["version"], "note": "OK"},
    )
    assert approved.status_code == 200, approved.text
    claim_now = approved.json()
    assert claim_now["status"] == "APPROVED" and claim_now["decided_by"] == "ada@example.com"
    expense = client.get(f"{base}/expenses/{claim_now['expense_id']}").json()
    assert expense["status"] == "APPROVED" and expense["total"] == "1250.50"
    assert expense["category"] == "Travel" and expense["reference"] == "RMB-0001"
    again = client.post(
        f"{base}/reimbursements/{mine['id']}/approve", json={"version": claim_now["version"]}
    )
    assert again.status_code == 422

    # Paying it pays the expense from HDFC.
    paid = client.post(
        f"{base}/reimbursements/{mine['id']}/pay",
        json={"version": claim_now["version"], "account_id": hdfc["id"], "reference": "UTR123"},
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "PAID"
    account = client.get(f"{base}/banking/accounts/{hdfc['id']}").json()
    assert account["balance"] == "98749.50"
    expense = client.get(f"{base}/expenses/{claim_now['expense_id']}").json()
    assert expense["payment_status"] == "PAID"

    # The employee sees it paid, and got an email for each step.
    assert client.get(f"{PORTAL}/reimbursements").json()[1]["status"] == "PAID"
    jobs()
    subjects = [
        email.message_from_bytes(raw, policy=policy.default)["Subject"]
        for raw in google_apis.gmail_sent[sent_before:]
    ]
    assert subjects == [
        "Your claim RMB-0001 is approved",
        "Your claim RMB-0001 has been paid",
    ]
    sheet = {r["Claim number"]: r for r in rows(google_apis, "Reimbursements")}
    assert sheet["RMB-0001"]["Status"] == "PAID"
    assert sheet["RMB-0002"]["Status"] == "SUBMITTED"


def test_reject_withdraw_and_privacy(client, google, org, base):
    _, ravi = onboard(client, base)
    _, sita = onboard(client, base, "Sita Rao", "sita@example.org", "98111 22233")
    assert sign_in(client, ravi).status_code == 200
    first = claim(client, key="r1").json()
    second = claim(client, key="r2").json()

    # Another employee can't see or touch Ravi's claims.
    assert sign_in(client, sita).status_code == 200
    assert client.get(f"{PORTAL}/reimbursements").json() == []
    assert client.get(f"{PORTAL}/reimbursements/{first['id']}/receipt").status_code == 404
    gone = client.post(f"{PORTAL}/reimbursements/{first['id']}/withdraw", json={"version": 1})
    assert gone.status_code == 404

    # A rejection needs a reason.
    bare = client.post(f"{base}/reimbursements/{first['id']}/reject", json={"version": 1})
    assert bare.status_code == 422
    rejected = client.post(
        f"{base}/reimbursements/{first['id']}/reject",
        json={"version": 1, "note": "Personal travel, not for work"},
    )
    assert rejected.status_code == 200 and rejected.json()["status"] == "REJECTED"
    paying = client.post(f"{base}/reimbursements/{first['id']}/pay", json={"version": 2})
    assert paying.status_code == 422

    # Ravi withdraws the other one while it waits; then it can't be decided.
    assert sign_in(client, ravi).status_code == 200
    withdrawn = client.post(f"{PORTAL}/reimbursements/{second['id']}/withdraw", json={"version": 1})
    assert withdrawn.json()["status"] == "WITHDRAWN"
    late = client.post(f"{base}/reimbursements/{second['id']}/approve", json={"version": 2})
    assert late.status_code == 422
    mine = {c["claim_number"]: c for c in client.get(f"{PORTAL}/reimbursements").json()}
    assert mine["RMB-0001"]["decision_note"] == "Personal travel, not for work"


def test_members_cant_see_claims(client, google, org, base):
    from tests.support import sign_in as user_sign_in

    invited = client.post(
        f"{base}/invitations", json={"email": "member@example.com", "role": "MEMBER"}
    )
    assert invited.status_code == 201, invited.text
    user_sign_in(client, google, sub="sub-member", email="member@example.com")
    assert client.get(f"{base}/reimbursements").status_code == 403
    assert client.get(f"{base}/finance/attention").json()["reimbursements"] == 0
