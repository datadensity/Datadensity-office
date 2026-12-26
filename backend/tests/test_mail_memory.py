"""Email in the company memory end to end (D-056, D-058): new, sent and past mail is
kept and searched by the copilot; only new mail reaches the Inbox and Documents;
invoices in the email body are filed; amounts filter exactly."""

import io
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from reportlab.pdfgen import canvas

from app.copilot.understanding import Intent, Topic, Understanding
from app.documents.extraction import DocumentType, Extraction
from app.integrations.gmail import GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from app.integrations.google_oauth import DRIVE_FILE_SCOPE
from app.mail_memory.text import without_head
from app.services.mail_memory.imports import MemoryPoller
from app.storage.codec import header_keys
from tests.support import API, LOGIN_SCOPES, setup_org, sign_in


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)  # ada, owner
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


@pytest.fixture
def sheet_rows(google_apis):
    def rows(tab: str) -> list[dict[str, str]]:
        (sid,) = google_apis.spreadsheets
        header, *body = google_apis.sheet(sid, tab).rows
        return [dict(zip(header_keys(header), r, strict=False)) for r in body if any(r)]

    return rows


def pdf_with(*lines: str) -> bytes:
    out = io.BytesIO()
    page = canvas.Canvas(out)
    for index, line in enumerate(lines):
        page.drawString(72, 760 - 18 * index, line)
    page.save()
    return out.getvalue()


def connect_gmail(client, google, org):
    start = client.get(
        f"{API}/integrations/gmail/connect",
        params={"organization_id": org["id"]},
        follow_redirects=False,
    )
    google.scopes = LOGIN_SCOPES | {DRIVE_FILE_SCOPE, GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE}
    done = client.get(
        f"{API}/auth/google/callback",
        params={
            "code": "ok",
            "state": parse_qs(urlparse(start.headers["location"]).query)["state"][0],
        },
        follow_redirects=False,
    )
    assert done.headers["location"].endswith("connected=gmail")


def sync(client, base, jobs):
    assert client.post(f"{base}/channels/gmail/sync").status_code == 202
    jobs()


def run_poller(client):
    runtime = client.app.state.runtime
    (poller,) = [p for p in runtime.pollers() if isinstance(p, MemoryPoller)]
    client.portal.call(poller.run_once)


def ask_mail(client, base, copilot, message: str, **reading):
    copilot.readings.append(Understanding(intent=Intent.FIND_RECORDS, topic=Topic.MAIL, **reading))
    res = client.post(f"{base}/copilot", json={"message": message, "history": []})
    assert res.status_code == 200, res.text
    return res.json()


def bill(total: str, vendor: str, number: str) -> Extraction:
    return Extraction(
        document_type=DocumentType.PURCHASE_INVOICE,
        summary=f"Invoice {number} from {vendor}",
        vendor_name=vendor,
        document_number=number,
        issue_date="2026-12-20",
        currency="INR",
        total=total,
    )


def test_all_mail_is_remembered_but_only_new_mail_reaches_the_app(
    client, google, google_apis, base, org, jobs, copilot, reader, sheet_rows
):
    # Two years ago: an invoice with a document, more than one step's worth of mail.
    long_ago = datetime.now(UTC) - timedelta(days=700)
    google_apis.add_mail(
        "old",
        sender="Landlord <landlord@estate.example>",
        subject="Office lease invoice",
        text="Rent for the year.",
        files=[
            (
                "L-7.pdf",
                "application/pdf",
                pdf_with("Tax Invoice No: L-7", "Subtotal 3,00,000.00", "Grand Total Rs 3,54,000"),
            )
        ],
        received=long_ago,
        arrived=False,
    )
    for n in range(30):
        google_apis.add_mail(
            f"past{n}",
            sender="news@shop.example",
            subject=f"Issue {n}",
            text="Shoes.",
            received=datetime.now(UTC) - timedelta(days=100 + n),
            arrived=False,
        )
    google_apis.add_mail(  # past the limit of three years
        "ancient",
        sender="x@example.org",
        subject="Ancient",
        received=datetime.now(UTC) - timedelta(days=1500),
        arrived=False,
    )
    google_apis.add_mail("junk", sender="x@example.org", subject="Win", labels=("SPAM",))
    connect_gmail(client, google, org)
    jobs()

    memory = client.get(f"{base}/mail-memory").json()
    (past,) = [i for i in memory["imports"] if i["source"] == "email"]
    assert (memory["emails"], past["state"], past["imported"]) == (31, "done", 31)
    # In the memory only: nothing in the Inbox or Documents, nothing read by the AI.
    assert sheet_rows("Messages") == [] and sheet_rows("Documents") == []
    assert reader.calls == []

    copilot.answers.append("The landlord's, for 354,000.")
    out = ask_mail(
        client, base, copilot, "invoices over 2.5 lakh", mail_kind="invoice", amount_min="250000"
    )
    (row,) = out["result"]["rows"]
    assert (row["cells"]["number"], row["cells"]["amount"]) == ("L-7", "354000.00")
    assert any("by rules" in n for n in out["result"]["notes"])

    # New mail: all of it is kept (not only finance mail), with attachments and what we send.
    google_apis.add_mail(
        "n2",
        sender="Ravi <ravi@vendor.example>",
        subject="Annual contract",
        text="Attached is the AMC.",
        files=[
            (
                "amc.pdf",
                "application/pdf",
                pdf_with("Annual maintenance contract", "Air conditioners, 12 units"),
            )
        ],
    )
    google_apis.add_mail(
        "n3",
        sender="ada@example.com",
        to="Neha <neha@example.org>",
        subject="Welcome",
        text="Open http://localhost:3000/join/secret-token to begin. The projector is in room 4.",
        labels=("SENT",),
    )
    sync(client, base, jobs)
    memory = client.get(f"{base}/mail-memory").json()
    assert (memory["emails"], memory["can_search"], memory["can_forget"]) == (33, True, True)
    assert memory["by_meaning"] is True

    # The attachment's own text is searchable, and the answer links to the email.
    copilot.answers.append("Ravi sent the air conditioner contract.")
    out = ask_mail(client, base, copilot, "the AC contract", mail_search="air conditioners units")
    row = out["result"]["rows"][0]
    assert out["reply"] == "Ravi sent the air conditioner contract."
    assert (row["cells"]["subject"], row["cells"]["found_in"]) == ("Annual contract", "amc.pdf")
    assert row["href"].startswith("https://mail.google.com/mail/?authuser=ada%40example.com#all/")
    assert "Air conditioners" in copilot.calls[-1]["findings"]  # what the answer is phrased from

    # What we sent, without the private link in it.
    out = ask_mail(client, base, copilot, "where is the projector", mail_search="projector")
    assert out["result"]["rows"][0]["cells"]["subject"] == "Welcome"
    assert "secret-token" not in copilot.calls[-1].get("findings", "")
    assert "[link]" in copilot.calls[-1]["findings"]

    # Beyond the import: Gmail's own search, without storing anything.
    out = ask_mail(client, base, copilot, "the ancient one", mail_search="ancient")
    assert [r["cells"]["subject"] for r in out["result"]["rows"]] == ["Ancient"]
    assert any("Gmail's own search" in n for n in out["result"]["notes"])


def test_search_by_meaning_finds_other_words(client, google, google_apis, base, org, jobs, copilot):
    connect_gmail(client, google, org)
    jobs()
    google_apis.add_mail(
        "m1",
        sender="Estate Office <office@estate.example>",
        subject="Documents for unit 4B",
        text="Find the signed lease deed for the premises.",
    )
    google_apis.add_mail("m2", sender="news@shop.example", subject="Picks", text="Shoes on sale.")
    sync(client, base, jobs)

    copilot.answers.append("The estate office sent it.")
    out = ask_mail(
        client, base, copilot, "where is the rent agreement", mail_search="rent agreement"
    )
    assert out["result"]["rows"][0]["cells"]["subject"] == "Documents for unit 4B"


@pytest.mark.words_only
def test_without_a_voyage_key_search_is_by_words(
    client, google, google_apis, base, org, jobs, copilot
):
    connect_gmail(client, google, org)
    jobs()
    google_apis.add_mail(
        "m1", sender="office@estate.example", subject="Unit 4B", text="The signed lease deed."
    )
    sync(client, base, jobs)
    assert client.get(f"{base}/mail-memory").json()["by_meaning"] is False

    out = ask_mail(client, base, copilot, "the rent agreement", mail_search="rent agreement")
    assert out["result"]["rows"] == []  # different words, and Gmail's search agrees
    copilot.answers.append("Found it.")
    out = ask_mail(client, base, copilot, "the lease deed", mail_search="lease deed")
    assert [r["cells"]["subject"] for r in out["result"]["rows"]] == ["Unit 4B"]


def test_invoices_over_an_amount_including_one_written_in_the_email(
    client, google, google_apis, base, org, jobs, copilot, reader, sheet_rows
):
    connect_gmail(client, google, org)
    jobs()
    google_apis.add_mail(
        "big",
        sender="Billing <billing@steel.example>",
        subject="December supply",
        files=[("SI-88.pdf", "application/pdf", pdf_with("Invoice SI-88"))],
    )
    google_apis.add_mail(
        "small",
        sender="Billing <billing@print.example>",
        subject="Visiting cards",
        files=[("P-12.pdf", "application/pdf", pdf_with("Invoice P-12"))],
    )
    # No attachment and no finance word in the subject: the invoice is the email itself.
    google_apis.add_mail(
        "body",
        sender="Orders <orders@cloud.example>",
        subject="Your order #4411",
        text="Thanks for your order.\nTax invoice CL-4411\nOrder total: Rs. 2,75,000.00",
    )
    reader.results += [
        bill("300000", "Tata Steel", "SI-88"),
        bill("1200", "Quick Print", "P-12"),
        bill("275000", "Cloud Co", "CL-4411"),
    ]
    sync(client, base, jobs)

    documents = sheet_rows("Documents")
    assert sorted(d["file_name"] for d in documents) == [
        "Email - Your order 4411.pdf",
        "P-12.pdf",
        "SI-88.pdf",
    ]
    assert len(reader.calls) == 3  # each document read once, and nothing else

    copilot.answers.append("Two invoices are above 2.5 lakh.")
    out = ask_mail(
        client,
        base,
        copilot,
        "bring out all the 250000rs+ invoices from my mail",
        mail_kind="invoice",
        amount_min="250000",
        currency="INR",
    )
    result = out["result"]
    assert result["title"] == "Documents found"
    assert [(r["cells"]["number"], r["cells"]["amount"]) for r in result["rows"]] == [
        ("SI-88", "300000.00"),
        ("CL-4411", "275000.00"),
    ]
    assert [r["cells"]["subject"] for r in result["rows"]] == [
        "December supply",
        "Your order #4411",
    ]

    # No currency said: the organisation's, so rupees are never compared with dollars.
    out = ask_mail(
        client, base, copilot, "invoices over 1000", mail_kind="invoice", amount_min="1000"
    )
    assert result["count"] == 2 and out["result"]["count"] == 3
    assert "Amounts are in INR." in out["result"]["notes"]

    # A scanned document has no text: what the reader found is searchable instead.
    copilot.answers.append("Tata Steel.")
    out = ask_mail(client, base, copilot, "the steel bill", mail_search="Tata Steel SI-88")
    assert out["result"]["rows"][0]["cells"]["subject"] == "December supply"


def test_only_owners_and_admins_search_and_only_the_owner_forgets(
    client, google, google_apis, base, org, jobs, copilot
):
    connect_gmail(client, google, org)
    jobs()
    google_apis.add_mail("m1", sender="x@example.org", subject="Hello", text="Hi there")
    sync(client, base, jobs)

    client.post(f"{base}/invitations", json={"email": "max@example.com"})  # MEMBER
    client.post(f"{base}/invitations", json={"email": "bob@example.com", "role": "ADMIN"})
    sign_in(client, google, sub="sub-max", email="max@example.com")
    out = ask_mail(client, base, copilot, "emails from x", mail_search="hello")
    assert out["reply"].startswith("Only owners and admins can search")
    assert out["result"] is None
    assert client.get(f"{base}/mail-memory").json()["can_search"] is False

    assert client.post(f"{base}/mail-memory/import").status_code == 403

    sign_in(client, google, sub="sub-bob", email="bob@example.com")
    assert client.delete(f"{base}/mail-memory").status_code == 403

    sign_in(client, google)  # ada, the owner
    assert client.delete(f"{base}/mail-memory").status_code == 204
    assert client.get(f"{base}/mail-memory").json()["emails"] == 0
    # Nothing comes back by itself; importing again brings it back.
    run_poller(client)
    jobs()
    assert client.get(f"{base}/mail-memory").json()["emails"] == 0
    assert client.post(f"{base}/mail-memory/import").status_code == 202
    jobs()
    assert client.get(f"{base}/mail-memory").json()["emails"] == 1


def test_the_table_shows_what_an_email_says_not_its_head():
    head = (
        "From: Meera <m@x.y>\nTo: a@b.c\nDate: 2024-12-26\nSubject: Lease\nAttachments: a.pdf\n\n"
    )
    assert without_head(head + "Deposit: three months\nSubject: to change") == (
        "Deposit: three months\nSubject: to change"
    )
    assert without_head("Just text") == "Just text"
