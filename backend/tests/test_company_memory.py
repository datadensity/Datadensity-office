"""Slack, WhatsApp and documents in the company memory (D-058): kept as they come
and from the past, found by the copilot, and answered only in private."""

import io
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.copilot.understanding import Intent, Topic, Understanding
from app.documents.extraction import DocumentType
from app.integrations.file_text import file_text
from app.mail_memory.estimate import estimate
from app.mail_memory.whatsapp_export import NotAChat, parse_export
from app.services.mail_memory.imports import MemoryPoller
from tests.support import API, setup_org, sign_in
from tests.test_channels_api import (
    connect_slack,
    connect_whatsapp,
    slack_event,
    wa_message,
    whatsapp_post,
)
from tests.test_mail_memory import ask_mail, bill, pdf_with


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


def memory(client, base):
    return client.get(f"{base}/mail-memory").json()


def imports(client, base):
    return {i["source"]: i for i in memory(client, base)["imports"]}


def poll(client):
    (poller,) = [p for p in client.app.state.runtime.pollers() if isinstance(p, MemoryPoller)]
    client.portal.call(poller.run_once)


def find(client, base, copilot, question, **reading):
    copilot.answers.append("Found.")
    out = ask_mail(client, base, copilot, question, **reading)
    return [r["cells"] | {"href": r["href"]} for r in out["result"]["rows"]]


def said(user, text, days_ago, **more):
    ts = f"{(datetime.now(UTC) - timedelta(days=days_ago)).timestamp():.6f}"
    return {"type": "message", "user": user, "text": text, "ts": ts, **more}


@pytest.fixture
def workspace(channel_apis):
    channel_apis.slack_user("U1", "ada@example.com", "Ada")
    channel_apis.slack_user("U2", "ravi@vendor.example", "Ravi Kumar")
    channel_apis.slack_files["https://files.slack.com/rates.pdf"] = pdf_with("Rate card 2024")
    channel_apis.slack_channels = [
        {"id": "C1", "name": "sales", "is_member": False, "is_private": False},
        {"id": "C2", "name": "founders", "is_member": True, "is_private": True},
        {"id": "C3", "name": "closed", "is_member": False, "is_archived": True},
    ]
    channel_apis.slack_history = {
        "C1": [
            said("U2", "too old", 1500),
            said("U2", "We agreed a 12% discount for Globex &amp; Sons", 700)
            | {"replies": [said("U1", "Fine by me <@U2>", 699)]},
            said("U1", "joined", 650, subtype="channel_join"),
            said(
                "U2",
                "New prices",
                600,
                files=[
                    {
                        "name": "rates.pdf",
                        "mimetype": "application/pdf",
                        "size": 900,
                        "url_private_download": "https://files.slack.com/rates.pdf",
                    }
                ],
            ),
            said("UBOT", "I am the app", 500),
            said("U1", "Stand-up at ten", 20),
        ],
        "C2": [said("U1", "Runway is nine months", 400)],
    }
    return channel_apis


def test_slack_channels_are_kept_from_the_past_and_as_they_come(
    client, base, org, jobs, workspace, copilot
):
    connect_slack(client, org)
    jobs()
    assert imports(client, base)["slack"]["state"] == "done"
    # Four in #sales (with the thread's answer; not the app's, not "joined"), one in #founders.
    assert memory(client, base)["slack"] == 5
    assert workspace.slack_channels[0]["is_member"]  # the app joined the public channel

    rows = find(client, base, copilot, "what discount", mail_search="discount Globex")
    # The message and the answer to it, the newer first.
    assert [(r["where"], r["sender"]) for r in rows] == [
        ("#sales", "Ada"),
        ("#sales", "Ravi Kumar"),
    ]
    assert rows[1]["subject"] == "We agreed a 12% discount for Globex & Sons"
    assert rows[1]["href"].startswith("https://acme.slack.com/archives/C1/p")
    findings = copilot.calls[-1]["findings"]
    assert "Text of the best matches" in findings
    # A short answer in a thread is found through what it answers.
    assert "In reply to: We agreed a 12% discount" in findings and "Fine by me @Ravi" in findings

    rows = find(client, base, copilot, "the rate card", mail_search="rate card")
    assert rows[0]["found_in"] == "rates.pdf"
    # A place and a period, without words: the newest first.
    since = (date.today() - timedelta(days=30)).isoformat()
    rows = find(client, base, copilot, "#sales lately", mail_from="sales", date_from=since)
    assert [r["subject"] for r in rows] == ["Stand-up at ten"]

    # As it comes: kept, but not answered and not in the Inbox (nobody asked the app).
    event = said("U2", "The Pune shipment left today", 0, channel="C1", channel_type="channel")
    assert slack_event(client, event).status_code == 200
    assert slack_event(client, event).status_code == 200  # delivered twice
    jobs()
    assert memory(client, base)["slack"] == 6
    assert workspace.slack_posts == [] and client.get(f"{base}/messages").json() == []
    rows = find(client, base, copilot, "the shipment", mail_search="shipment", mail_source="slack")
    assert rows[0]["where"] == "#sales"
    assert find(client, base, copilot, "x", mail_search="shipment", mail_source="whatsapp") == []


def test_slack_installed_before_channel_permissions_says_what_to_do(
    client, base, org, jobs, workspace
):
    workspace.slack_missing_scope = True
    connect_slack(client, org)
    jobs()
    state = imports(client, base)["slack"]
    assert state["state"] == "error" and "press Reconnect" in state["error"]
    workspace.slack_missing_scope = False
    connect_slack(client, org)
    jobs()
    assert imports(client, base)["slack"]["state"] == "done"


def test_the_memory_answers_in_private_only(client, base, org, jobs, workspace, copilot):
    connect_slack(client, org)
    jobs()
    reading = Understanding(
        intent=Intent.QUESTION, topic=Topic.MAIL, mail_search="runway", mail_source="slack"
    )
    copilot.readings += [reading, reading]
    copilot.answers.append("Nine months.")
    ask = {"user": "U1", "text": "<@UBOT> what's our runway?"}
    slack_event(client, {"type": "app_mention", "channel": "C1", "ts": "1.1", **ask})
    jobs()
    assert "direct message" in workspace.slack_posts[-1]["text"]
    dm = {"type": "message", "channel": "D1", "channel_type": "im", "ts": "2.1", **ask}
    slack_event(client, dm)
    jobs()
    assert workspace.slack_posts[-1]["text"] == "Nine months."


def export_zip(chat: str, **files: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("_chat.txt", chat)
        for name, content in files.items():
            z.writestr(name.replace("__", "."), content)
    return out.getvalue()


CHAT = (
    "[14/03/24, 9:05:33\u202fPM] Suresh Transport: \u200eMessages are end-to-end encrypted\n"
    "[14/03/24, 9:06:01\u202fPM] Suresh Transport: Truck MH12 reaches Nashik on Friday\n"
    "gate pass is attached\n"
    "[15/03/24, 8:00:00\u202fAM] Ada: \u200e<attached: pass.pdf>\n"
)


def test_whatsapp_messages_and_exported_chats(client, google, base, jobs, copilot, channel_apis):
    connect_whatsapp(client, base)
    message = wa_message(
        "wamid." + "X" * 80, sender="919811111111", type="text", text={"body": "Cement is 380 now"}
    )
    assert whatsapp_post(client, message).status_code == 200
    jobs()
    rows = find(client, base, copilot, "cement price", mail_search="cement")
    assert (rows[0]["where"], rows[0]["href"]) == ("Ada", None)

    content = export_zip(CHAT, pass__pdf=pdf_with("Gate pass 5521"))
    name = "WhatsApp Chat - Suresh Transport.zip"
    url = f"{base}/mail-memory/whatsapp"
    done = client.post(url, files={"file": (name, content, "application/zip")})
    assert done.status_code == 200, done.text
    assert done.json() == {
        "name": "Suresh Transport",
        "messages": 3,
        "days": 2,
        "first": "2024-03-14",
        "last": "2024-03-15",
    }
    jobs()
    rows = find(client, base, copilot, "the truck to Nashik", mail_search="truck Nashik")
    assert rows[0]["where"] == "Suresh Transport" and rows[0]["received"] == "2024-03-14"
    assert "gate pass is attached" in copilot.calls[-1]["findings"]
    rows = find(client, base, copilot, "gate pass", mail_search="5521", mail_source="whatsapp")
    assert rows[0]["found_in"] == "pass.pdf"

    # Exported again a week later: the new day is added, nothing twice.
    longer = CHAT + "[22/03/24, 8:00:00\u202fAM] Ada: Received, thanks\n"
    client.post(url, files={"file": (name, export_zip(longer), "application/zip")})
    assert memory(client, base)["whatsapp"] == 1 + 3

    # A rare word says more than a common one, and more than being newer.
    days = [("1", "office chai"), ("2", "office lease in Andheri"), ("3", "office office")]
    chat = "".join(f"0{d}/04/24, 9:00 am - Ada: {text}\n" for d, text in days)
    client.post(url, files={"file": ("WhatsApp Chat with Desk.txt", chat.encode(), "text/plain")})
    rows = find(client, base, copilot, "Andheri office", mail_search="office Andheri")
    assert [r["received"][-2:] for r in rows] == ["02", "03", "01"]

    bad = client.post(url, files={"file": ("notes.txt", b"hello", "text/plain")})
    assert bad.status_code == 422 and "Export chat" in bad.json()["error"]["message"]
    client.post(f"{base}/invitations", json={"email": "max@example.com"})
    sign_in(client, google, sub="sub-max", email="max@example.com")
    refused = client.post(url, files={"file": (name, content, "application/zip")})
    assert refused.status_code == 403


def test_uploaded_documents_and_what_the_app_had_before(
    client, base, org, jobs, copilot, reader, db
):
    reader.results.append(bill("410000", "Otis Lifts", "OT-9"))
    file = ("lift.pdf", pdf_with("Invoice OT-9", "Elevator overhaul"), "application/pdf")
    document = client.post(f"{base}/documents", files={"file": file}).json()
    jobs()
    rows = find(
        client, base, copilot, "over 4 lakh", mail_kind="invoice", amount_min="400000", mail_from=""
    )
    assert (rows[0]["number"], rows[0]["href"]) == ("OT-9", f"/documents/{document['id']}")
    assert find(client, base, copilot, "x", mail_search="elevator overhaul")[0]["found_in"]
    # Asked by the company's name, which is on the document but isn't its sender.
    assert find(client, base, copilot, "x", mail_from="Otis")[0]["subject"] == "lift.pdf"

    # As if the document were from before the memory: the import brings it back unread.
    assert client.delete(f"{base}/mail-memory").status_code == 204
    assert client.post(f"{base}/mail-memory/import").status_code == 202
    jobs()
    assert imports(client, base)["records"]["state"] == "done"
    now = memory(client, base)
    assert (now["files"], now["documents"], len(reader.calls)) == (1, 1, 1)

    # The poller starts what a new organisation doesn't have yet, and repeats nothing.
    poll(client)
    jobs()
    assert memory(client, base)["files"] == 1


def test_imports_wait_when_the_memory_is_full(client, base, org, jobs, workspace, settings):
    settings.memory_max_mb = 0
    connect_slack(client, org)
    worker = client.app.state.runtime.job_worker()

    async def drain():
        while await worker.run_once():
            pass

    client.portal.call(drain)
    assert imports(client, base)["slack"]["state"] == "full"
    # What is said now is still kept.
    event = said("U2", "Live message", 0, channel="C1", channel_type="channel")
    slack_event(client, event)
    client.portal.call(drain)
    assert memory(client, base)["slack"] == 1


# --- The pure parts --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "amount", "currency", "number"),
    [
        (
            "Tax Invoice No: SI-88/24\nSub Total 1,00,000.00\nGrand Total\n₹ 1,18,000.00",
            DocumentType.PURCHASE_INVOICE,
            "118000.00",
            "INR",
            "SI-88/24",
        ),
        ("INVOICE #A-1234 Total: $49.00", DocumentType.PURCHASE_INVOICE, "49.00", "USD", "A-1234"),
        ("Receipt from Uber. Total 230.50", DocumentType.EXPENSE_RECEIPT, "230.50", "INR", ""),
        # A year or a count after a label isn't an amount.
        ("Invoice INV-7 amount due by 2023, total 5 items", None, None, "INR", "INV-7"),
    ],
)
def test_amounts_from_text(text, kind, amount, currency, number):
    found = estimate(text, sent=False, base_currency="INR")
    assert found.kind == (kind or DocumentType.PURCHASE_INVOICE).value
    assert found.amount == (Decimal(amount) if amount else None)
    assert (found.currency, found.number) == (currency, number)


def test_what_is_not_an_invoice():
    assert (
        estimate("Quotation, invoice to follow. Total Rs 500.00", sent=False, base_currency="INR")
        is None
    )
    assert estimate("See you at 5", sent=False, base_currency="INR") is None
    sent = estimate("Invoice INV-1 Total Rs 500.00", sent=True, base_currency="INR")
    assert sent.kind == DocumentType.SALES_INVOICE.value


def test_reading_exported_chats():
    android = (
        "1/25/24, 9:05 pm - Ada created group\n"
        "1/25/24, 9:06 pm - Ada: a: b\n"
        "1/26/24, 1:00 am - Raj: hi"
    )
    chat = parse_export(android.encode(), "WhatsApp Chat with Site team (1).txt")
    assert (chat.name, [d.day for d in chat.days]) == (
        "Site team",
        [date(2024, 1, 25), date(2024, 1, 26)],  # month first: there is no month 25
    )
    assert chat.days[0].text == "9:06 pm Ada: a: b"
    with pytest.raises(NotAChat):
        parse_export(b"just a note", "x.txt")


def test_office_files_have_text():
    def office(**parts):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, xml in parts.items():
                z.writestr(name.replace("__", "/") + ".xml", xml)
        return out.getvalue()

    word = office(
        word__document="<w:p><w:t>Notice &amp; terms</w:t></w:p><w:p><w:t>Two</w:t></w:p>"
    )
    assert file_text(word, "a.docx").split("\n")[:2] == ["Notice & terms", "Two"]
    row = '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>42</v></c></row>'
    sheet = office(
        xl__sharedStrings="<sst><si><t>Steel</t></si></sst>",
        xl__worksheets__sheet1=row,
    )
    assert file_text(sheet, "a.xlsx") == "Steel\t42"
    assert file_text(b"not a zip", "a.docx") == ""
