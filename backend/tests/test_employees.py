"""Employees and onboarding (HR part 1, D-048)."""

import email
import io
import json
from datetime import date, timedelta
from email import policy
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image

from app.hr import rules
from app.hr.id_card import CardDetails, UnreadablePhoto, check_photo, render
from app.hr.pins import check_pin
from app.integrations.gmail import GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from app.integrations.google_oauth import DRIVE_FILE_SCOPE
from tests.support import API, LOGIN_SCOPES, setup_org, sign_in

AADHAAR = "2341 2341 2346"  # passes the Verhoeff check
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def jpeg(size=(300, 400), color=(90, 120, 160)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


# --- Rules -----------------------------------------------------------------------------


def test_aadhaar_is_checked_and_cut_to_its_last_four_digits():
    assert rules.aadhaar_last4(AADHAAR) == "2346"
    for bad, says in [
        ("2341 2341 2345", "valid"),  # one digit off: the checksum catches it
        ("1234 5678 901", "12 digits"),
        ("0341 2341 2346", "start with 0 or 1"),
    ]:
        with pytest.raises(ValueError, match=says):
            rules.aadhaar_last4(bad)


def test_pan_phone_pin_and_codes():
    assert rules.pan(" abcpe1234f ") == "ABCPE1234F"
    with pytest.raises(ValueError, match="4th letter"):
        rules.pan("ABCCE1234F")  # a company's PAN
    assert rules.mobile("098765 43210") == rules.mobile("+91 98765-43210") == "+919876543210"
    with pytest.raises(ValueError):
        rules.mobile("12345")
    for weak in ("111111", "123456", "654321", "12345"):
        with pytest.raises(ValueError):
            rules.pin(weak)
    assert rules.pin("482916") == "482916"
    assert rules.employee_prefix("Data Density Labs", set()) == "DDL"
    assert rules.employee_prefix("Data Density Labs", {"DDL"}) == "DAT"
    assert rules.employee_prefix("Ünïcode ₹ Co", set()) == "UNI"  # two words: first letters
    assert rules.employee_code("DDL", ["DDL-0002", "XYZ-0099"]) == "DDL-0003"
    assert rules.normalize_code(" ddl-3 ") == "DDL-0003"
    today = date(2026, 12, 25)
    with pytest.raises(ValueError, match="14"):
        rules.date_of_birth(date(2020, 1, 1), today)


def test_the_id_card_is_a_card_sized_png():
    png = render(
        CardDetails("Acme Labs", "Ravi Kumar", "Accountant", "ACM-0001", "Finance", date.today()),
        jpeg(),
    )
    with Image.open(io.BytesIO(png)) as card:
        assert card.format == "PNG" and card.size == (1011, 638)
    # Without a photo it shows initials instead.
    assert render(CardDetails("Acme", "Ravi Kumar", "Intern", "ACM-0002"), None)[:4] == b"\x89PNG"


def test_photos_are_only_jpeg_png_or_webp():
    check_photo(jpeg())
    tiff = io.BytesIO()
    Image.new("RGB", (30, 40)).save(tiff, "TIFF")
    for content in (tiff.getvalue(), b"not an image"):
        with pytest.raises(UnreadablePhoto):
            check_photo(content)


# --- Through the API ---------------------------------------------------------------------


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


def form(policies_version: str, **changes) -> dict:
    data = {
        "email": "ravi@example.org",
        "phone": "98765 43210",
        "date_of_birth": "1996-04-12",
        "gender": "MALE",
        "blood_group": "b+",
        "current_address": "12, MG Road, Bengaluru 560001",
        "emergency_contact_name": "Sita Kumar",
        "emergency_contact_relation": "Mother",
        "emergency_contact_phone": "91234 56780",
        "pan": "abcpe1234f",
        "aadhaar_number": AADHAAR,
        "bank_account_number": "50100123456789",
        "bank_ifsc": "hdfc0001234",
        "pin": "482916",
        "consent": True,
        "accept_policies": True,
        "policies_version": policies_version,
    }
    data.update(changes)
    return data


def files(**changes):
    out = {
        "photo": ("me.jpg", jpeg(), "image/jpeg"),
        "aadhaar_front": ("aadhaar.jpg", jpeg(color=(1, 2, 3)), "image/jpeg"),
        "pan": ("pan.pdf", PDF, "application/pdf"),
    }
    out.update(changes)
    return {k: v for k, v in out.items() if v is not None}


def token_of(url: str) -> str:
    return url.rsplit("/join/", 1)[1]


def rows(google_apis, tab: str) -> list[dict[str, str]]:
    (sid,) = google_apis.spreadsheets
    header, *body = google_apis.sheet(sid, tab).rows
    return [dict(zip(header, r, strict=False)) for r in body if any(r)]


def connect_gmail(client, google, org):
    scopes = LOGIN_SCOPES | {DRIVE_FILE_SCOPE, GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE}
    start = client.get(
        f"{API}/integrations/gmail/connect",
        params={"organization_id": org["id"]},
        follow_redirects=False,
    )
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    google.scopes = scopes
    google.refresh_token = "refresh-gmail"
    return client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )


def test_onboarding_from_link_to_welcome_email(client, google, google_apis, org, base, jobs):
    assert connect_gmail(client, google, org).headers["location"].endswith("connected=gmail")
    jobs()  # Gmail's first sync

    made = client.post(
        f"{base}/employees",
        json={
            "name": "Ravi  Kumar",
            "designation": "Accountant",
            "department": "Finance",
            "joining_date": "2027-01-04",
            "monthly_gross": "45000",
            "email": "ravi@example.org",
        },
        headers={"Idempotency-Key": "emp-1"},
    )
    assert made.status_code == 201, made.text
    employee, link = made.json()["employee"], made.json()["link"]
    assert employee["employee_code"] == "ACM-0001" and employee["status"] == "INVITED"
    assert employee["name"] == "Ravi Kumar"
    assert link["url"].startswith("http://localhost:3000/join/")
    token = token_of(link["url"])

    # The link goes to the employee by email, from the connected Gmail (D-053).
    assert (link["emailed_to"], link["email_error"]) == ("ravi@example.org", None)
    (invite,) = google_apis.gmail_sent
    invite_msg = email.message_from_bytes(invite, policy=policy.default)
    assert invite_msg["To"] == "Ravi Kumar <ravi@example.org>"
    assert invite_msg["Subject"].startswith("Your onboarding at Acme Labs")
    assert link["url"] in invite_msg.get_body(("plain",)).get_content()

    # The new employee opens the link: no sign-in, the policies to accept.
    client.cookies.clear()
    opened = client.get(f"{API}/join/{token}")
    assert opened.status_code == 200, opened.text
    info = opened.json()
    assert (info["organization"], info["name"], info["designation"]) == (
        "Acme Labs",
        "Ravi Kumar",
        "Accountant",
    )
    assert "Code of conduct" in info["policies"]
    assert info["email"] == "ravi@example.org"  # the form starts with it

    # Mistakes come back field by field, and don't use up the link.
    bad = client.post(
        f"{API}/join/{token}",
        data={"data": json.dumps(form(info["policies_version"], aadhaar_number="2341 2341 2345"))},
        files=files(),
    )
    assert bad.status_code == 422 and "aadhaar_number" in bad.json()["error"]["details"]["fields"]
    no_photo = client.post(
        f"{API}/join/{token}",
        data={"data": json.dumps(form(info["policies_version"]))},
        files=files(photo=("me.pdf", PDF, "application/pdf")),
    )
    assert no_photo.status_code == 422
    assert "photo" in no_photo.json()["error"]["details"]["fields"]

    done = client.post(
        f"{API}/join/{token}",
        data={"data": json.dumps(form(info["policies_version"]))},
        files=files(aadhaar_back=("back.png", _png(), "image/png")),
    )
    assert done.status_code == 200, done.text
    assert done.json() == {"employee_code": "ACM-0001", "email": "ravi@example.org"}

    # Single use: the link is spent.
    again = client.get(f"{API}/join/{token}")
    assert again.status_code == 404 and again.json()["error"]["code"] == "invalid_link"
    resubmit = client.post(
        f"{API}/join/{token}",
        data={"data": json.dumps(form(info["policies_version"]))},
        files=files(),
    )
    assert resubmit.status_code == 404

    # The sheet keeps the last 4 Aadhaar digits only, and the files are in Drive.
    (row,) = rows(google_apis, "Employees")
    assert row["Status"] == "ACTIVE" and row["Aadhaar last4"] == "2346"
    assert AADHAAR.replace(" ", "") not in json.dumps(rows(google_apis, "Employees"))
    assert row["PAN"] == "ABCPE1234F" and row["Phone"] == "+919876543210"
    assert row["Blood group"] == "B+" and row["Bank IFSC"] == "HDFC0001234"
    hr = [f for f in google_apis.files.values() if f["name"] == "HR"]
    assert len(hr) == 1
    folder = next(f for f in google_apis.files.values() if f["name"] == "ACM-0001 Ravi Kumar")
    assert folder["parents"] == [hr[0]["id"]]
    # Personal data is audited as changed, without its values.
    audit = json.dumps(rows(google_apis, "AuditLog"))
    assert "ABCPE1234F" not in audit and "+919876543210" not in audit

    # The welcome job: E-ID card + joining letter, filed and emailed.
    jobs()
    invite_again, sent = google_apis.gmail_sent
    msg = email.message_from_bytes(sent, policy=policy.default)
    assert msg["To"] == "Ravi Kumar <ravi@example.org>"
    assert msg["Subject"] == "Welcome to Acme Labs, Ravi"
    names = sorted(p.get_filename() for p in msg.iter_attachments())
    assert names == ["E-ID-ACM-0001.png", "Joining-letter-ACM-0001.pdf"]
    in_folder = {f["name"] for f in google_apis.files.values() if f["parents"] == [folder["id"]]}
    assert {"E-ID ACM-0001.png", "Joining letter ACM-0001.pdf"} <= in_folder

    sign_in(client, google)
    viewed = client.get(f"{base}/employees/{employee['id']}").json()
    assert viewed["welcome_status"] == "SENT" and viewed["portal_ready"] is True
    # Only what the employee uploaded; the card and letter are downloads of their own.
    assert set(viewed["files"]) == {"photo", "aadhaar_front", "aadhaar_back", "pan"}
    assert viewed["policies_accepted_at"] and viewed["policies_version"] == info["policies_version"]

    photo = client.get(f"{base}/employees/{employee['id']}/files/photo")
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/jpeg"
    assert photo.headers["cache-control"] == "no-store"
    # Only our own pages may frame it (an Aadhaar PDF is shown in an iframe).
    assert photo.headers["content-security-policy"].startswith("frame-ancestors http")
    card = client.get(f"{base}/employees/{employee['id']}/id-card")
    assert card.headers["content-type"] == "image/png"
    letter = client.get(f"{base}/employees/{employee['id']}/joining-letter")
    assert letter.content.startswith(b"%PDF")

    # A manager corrects a detail; the PIN is stored hashed only.
    fixed = client.put(
        f"{base}/employees/{employee['id']}",
        json={
            **_editable(viewed),
            "designation": "Senior Accountant",
            "version": viewed["version"],
        },
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["designation"] == "Senior Accountant"

    async def pin_hash(db):
        from sqlalchemy import select

        from app.db.models import EmployeeAccess

        return await db.scalar(select(EmployeeAccess.pin_hash))

    stored = client.portal.call(_with_db, client, pin_hash)
    assert stored.startswith("scrypt$") and "482916" not in stored and check_pin("482916", stored)


def test_without_send_permission_the_welcome_waits_for_a_resend(
    client, google, google_apis, org, base, jobs, db
):
    connect_gmail(client, google, org)
    jobs()

    async def read_only(session):
        """A mailbox connected before sending was asked for."""
        from sqlalchemy import select

        from app.db.models import GoogleCredential

        for credential in await session.scalars(select(GoogleCredential)):
            credential.scopes = " ".join(
                x for x in credential.scopes.split() if x != GMAIL_SEND_SCOPE
            )
        await session.commit()

    db(read_only)
    made = client.post(
        f"{base}/employees",
        json={
            "name": "Asha Rao",
            "designation": "Designer",
            "monthly_gross": "30000",
            "email": "asha@example.org",
        },
    )
    eid, token = made.json()["employee"]["id"], token_of(made.json()["link"]["url"])
    # No sending allowed: the link is still made, with the reason it wasn't emailed.
    assert made.json()["link"]["emailed_to"] is None
    assert made.json()["link"]["email_error"].startswith("Reconnect Gmail")
    client.cookies.clear()
    version = client.get(f"{API}/join/{token}").json()["policies_version"]
    ok = client.post(f"{API}/join/{token}", data={"data": json.dumps(form(version))}, files=files())
    assert ok.status_code == 200, ok.text
    jobs()
    assert google_apis.gmail_sent == []
    sign_in(client, google)
    viewed = client.get(f"{base}/employees/{eid}").json()
    assert viewed["status"] == "ACTIVE" and viewed["welcome_status"] == "FAILED"
    assert "Reconnect Gmail" in viewed["welcome_error"]
    card = client.get(f"{base}/employees/{eid}/id-card")
    assert card.status_code == 200  # the card is ready to download anyway

    connect_gmail(client, google, org)  # reconnect with sending allowed
    assert client.post(f"{base}/employees/{eid}/welcome").json()["welcome_status"] == "PENDING"
    jobs()
    assert len(google_apis.gmail_sent) == 1
    assert client.get(f"{base}/employees/{eid}").json()["welcome_status"] == "SENT"


def test_links_expire_are_replaced_and_cant_be_guessed(client, google, org, base, db):
    made = client.post(
        f"{base}/employees",
        json={
            "name": "Kiran",
            "designation": "Driver",
            "monthly_gross": "30000",
            "email": "kiran@example.org",
        },
    )
    eid, first = made.json()["employee"]["id"], token_of(made.json()["link"]["url"])

    # A new link replaces the old one.
    renewed = client.post(f"{base}/employees/{eid}/link").json()
    second = token_of(renewed["url"])
    # No Gmail connected: the new link is shown to copy, with what to do (D-053).
    assert renewed["emailed_to"] is None and renewed["email_error"].startswith("Connect Gmail")
    assert renewed["email_error"].endswith("send emails.")
    client.cookies.clear()
    assert client.get(f"{API}/join/{first}").status_code == 404
    assert client.get(f"{API}/join/{second}").status_code == 200
    for guess in ("x" * 43, "short", "has space in it but long enough"):
        res = client.get(f"{API}/join/{guess}")
        assert res.status_code == 404 and res.json()["error"]["code"] == "invalid_link"

    # After 24 hours it no longer works.
    async def expire(session):
        from sqlalchemy import update

        from app.db.base import utc_now
        from app.db.models import EmployeeAccess

        await session.execute(
            update(EmployeeAccess).values(invite_expires_at=utc_now() - timedelta(minutes=1))
        )
        await session.commit()

    db(expire)
    assert client.get(f"{API}/join/{second}").status_code == 404
    sign_in(client, google)
    viewed = client.get(f"{base}/employees/{eid}").json()
    assert viewed["link_expired"] is True and viewed["link_expires_at"] is None


def test_changed_policies_must_be_read_again(client, google, org, base):
    made = client.post(
        f"{base}/employees",
        json={
            "name": "Meera",
            "designation": "Analyst",
            "monthly_gross": "30000",
            "email": "meera@example.org",
        },
    )
    token = token_of(made.json()["link"]["url"])
    old = client.get(f"{base}/hr/settings").json()["policies_version"]
    saved = client.put(
        f"{base}/hr/settings",
        json={
            "policies": "1. Be kind\nAlways.",
            "signatory_name": "A. Founder",
            "signatory_title": "Director",
        },
    ).json()
    assert saved["uses_default_policies"] is False and saved["policies_version"] != old
    client.cookies.clear()
    assert client.get(f"{API}/join/{token}").json()["policies"] == "1. Be kind\nAlways."
    stale = client.post(f"{API}/join/{token}", data={"data": json.dumps(form(old))}, files=files())
    assert stale.status_code == 409
    # The link still works after the refusal.
    fresh = client.post(
        f"{API}/join/{token}",
        data={"data": json.dumps(form(saved["policies_version"]))},
        files=files(),
    )
    assert fresh.status_code == 200, fresh.text


def test_members_cant_see_employees(client, google, org, base):
    client.post(
        f"{base}/employees",
        json={
            "name": "Raj",
            "designation": "Sales",
            "monthly_gross": "30000",
            "email": "raj@example.org",
        },
    )
    assert client.post(f"{base}/invitations", json={"email": "bob@example.com"}).status_code == 201
    sign_in(client, google, sub="sub-bob", email="bob@example.com")
    assert client.get(f"{base}/employees").status_code == 403
    assert client.get(f"{base}/hr/settings").status_code == 403
    sign_in(client, google)
    assert len(client.get(f"{base}/employees").json()) == 1
    # Codes are per organisation and never reused.
    second = client.post(
        f"{base}/employees",
        json={
            "name": "Sam",
            "designation": "Sales",
            "monthly_gross": "30000",
            "email": "sam@example.org",
        },
    )
    assert second.json()["employee"]["employee_code"] == "ACM-0002"


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (20, 20), (200, 10, 10)).save(out, "PNG")
    return out.getvalue()


def _editable(e: dict) -> dict:
    keys = (
        "name designation department joining_date email phone date_of_birth gender blood_group "
        "father_or_spouse_name current_address permanent_address emergency_contact_name "
        "emergency_contact_relation emergency_contact_phone pan bank_account_name "
        "bank_account_number bank_ifsc notes monthly_gross"
    ).split()
    return {k: e[k] for k in keys}


async def _with_db(client, fn):
    async with client.app.state.session_factory() as session:
        return await fn(session)
