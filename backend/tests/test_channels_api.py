"""Channels end to end (plan §8): webhooks and Gmail sync → message pipeline →
documents, drafts, replies; approval notices and decisions in Slack and WhatsApp.

Slack, Meta and Google are fakes (tests/fake_channel_apis.py, fake_google_apis.py);
everything else is the real app, on the test database and a fake spreadsheet.
"""

import json
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from sqlalchemy import select

from app.copilot.understanding import Intent, Understanding
from app.db.models import ChannelNotification
from app.integrations.gmail import GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from app.integrations.google_oauth import DRIVE_FILE_SCOPE
from app.integrations.signatures import meta_signature, slack_signature
from app.storage.codec import header_keys
from tests.conftest import SLACK_SIGNING_SECRET, WHATSAPP_APP_SECRET
from tests.fake_channel_apis import PHONE_NUMBER_ID, SLACK_TOKEN, WA_TOKEN
from tests.support import API, LOGIN_SCOPES, setup_org, sign_in

PDF = b"%PDF-1.7\n% a bill from a channel\n"
ADA_PHONE = "919876543210"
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


# --- Webhook helpers ------------------------------------------------------------------------


def slack_post(client, path: str, body: bytes, content_type: str, *, secret=SLACK_SIGNING_SECRET):
    ts = str(int(time.time()))
    return client.post(
        f"{API}/webhooks/slack/{path}",
        content=body,
        headers={
            "content-type": content_type,
            "x-slack-request-timestamp": ts,
            "x-slack-signature": slack_signature(secret, ts, body),
        },
    )


def slack_event(client, event: dict[str, Any], **kwargs):
    body = json.dumps({"type": "event_callback", "team_id": "T1", "event": event}).encode()
    return slack_post(client, "events", body, "application/json", **kwargs)


def slack_interaction(client, payload: dict[str, Any]):
    body = urlencode({"payload": json.dumps(payload)}).encode()
    return slack_post(client, "interactions", body, "application/x-www-form-urlencoded")


def whatsapp_post(client, value: dict[str, Any], *, secret=WHATSAPP_APP_SECRET):
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WABA1",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {"phone_number_id": PHONE_NUMBER_ID},
                                **value,
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()
    return client.post(
        f"{API}/webhooks/whatsapp",
        content=body,
        headers={
            "content-type": "application/json",
            "x-hub-signature-256": meta_signature(secret, body),
        },
    )


def wa_message(message_id: str, sender: str = ADA_PHONE, **content: Any) -> dict[str, Any]:
    return {
        "contacts": [{"wa_id": sender, "profile": {"name": "Ada"}}],
        "messages": [{"from": sender, "id": message_id, "timestamp": "1766300000", **content}],
    }


def connect_whatsapp(client, base, *, template: str | None = "approval_request"):
    res = client.put(
        f"{base}/channels/whatsapp",
        json={
            "phone_number_id": PHONE_NUMBER_ID,
            "access_token": WA_TOKEN,
            "template_name": template,
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def connect_slack(client, org):
    start = client.get(
        f"{API}/integrations/slack/connect",
        params={"organization_id": org["id"]},
        follow_redirects=False,
    )
    assert start.status_code == 302 and start.headers["location"].startswith("https://slack.com/")
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    return client.get(
        f"{API}/integrations/slack/callback",
        params={"code": "good-code", "state": state},
        follow_redirects=False,
    )


def draft_invoice(client, base, customer_name: str = "Acme Pvt Ltd") -> dict:
    customer = client.post(f"{base}/customers", json={"name": customer_name}).json()
    body = {"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [LINE]}
    res = client.post(f"{base}/invoices", json=body)
    assert res.status_code == 201, res.text
    return res.json()


# --- WhatsApp ---------------------------------------------------------------------------------


def test_whatsapp_connection_and_member_numbers(client, base):
    wrong = client.put(
        f"{base}/channels/whatsapp",
        json={"phone_number_id": PHONE_NUMBER_ID, "access_token": "not-a-token"},
    )
    assert wrong.status_code == 422 and "Meta rejected" in wrong.json()["error"]["message"]

    conn = connect_whatsapp(client, base)
    assert conn["display_name"] == "Acme Labs"
    assert conn["settings"]["template_name"] == "approval_request"

    # Only the template can change; the stored token is kept.
    again = client.put(
        f"{base}/channels/whatsapp",
        json={"phone_number_id": PHONE_NUMBER_ID, "template_name": "lp_approval"},
    )
    assert again.status_code == 200 and again.json()["settings"]["template_name"] == "lp_approval"

    bad = client.put(f"{base}/channels/me/whatsapp", json={"number": "012345"})
    assert bad.status_code == 422
    mine = client.put(f"{base}/channels/me/whatsapp", json={"number": "+91 98765-43210"})
    assert mine.json()["address"] == ADA_PHONE

    overview = client.get(f"{base}/channels")
    data = overview.json()
    assert WA_TOKEN not in overview.text  # tokens never leave the server
    assert data["available"] == {"gmail": True, "slack": True, "whatsapp": True}
    assert [c["channel"] for c in data["connections"]] == ["WHATSAPP"]
    assert data["mine"][0]["address"] == ADA_PHONE and data["can_manage"] is True
    assert data["webhooks"]["whatsapp"].endswith("/api/v1/webhooks/whatsapp")

    assert client.delete(f"{base}/channels/me/WHATSAPP").status_code == 204
    assert client.delete(f"{base}/channels/WHATSAPP").status_code == 204
    assert client.get(f"{base}/channels").json()["connections"] == []


def test_whatsapp_webhook_is_verified(client, base):
    params = {
        "hub.mode": "subscribe",
        "hub.verify_token": "verify-me",
        "hub.challenge": "1158201444",
    }
    ok = client.get(f"{API}/webhooks/whatsapp", params=params)
    assert ok.status_code == 200 and ok.text == "1158201444"
    wrong = client.get(f"{API}/webhooks/whatsapp", params={**params, "hub.verify_token": "nope"})
    assert wrong.status_code == 403

    forged = whatsapp_post(client, wa_message("wamid.X", text={"body": "hi"}), secret="wrong")
    assert forged.status_code == 401


def test_whatsapp_files_and_instructions_from_a_member(
    client, base, org, jobs, channel_apis, copilot, sheet
):
    connect_whatsapp(client, base)
    client.put(f"{base}/channels/me/whatsapp", json={"number": f"+{ADA_PHONE}"})

    # A bill as a WhatsApp document: filed as a Document of this message.
    channel_apis.media["MEDIA1"] = ("application/pdf", PDF)
    doc_msg = wa_message(
        "wamid.IN1",
        type="document",
        document={"id": "MEDIA1", "filename": "uber.pdf", "mime_type": "application/pdf"},
    )
    assert whatsapp_post(client, doc_msg).status_code == 200
    assert whatsapp_post(client, doc_msg).status_code == 200  # Meta retries: still one message
    jobs()

    (message,) = client.get(f"{base}/messages").json()
    assert (message["channel"], message["processing_status"], message["intent"]) == (
        "whatsapp",
        "DONE",
        "documents",
    )
    assert message["sender_kind"] == "member" and message["member"] == "ada@example.com"
    document_id = message["attachments"][0]["document_id"]
    (doc,) = sheet("Documents")
    assert (doc["id"], doc["source"], doc["message_id"]) == (document_id, "whatsapp", message["id"])
    reply = channel_apis.wa_sent[-1]
    assert reply["to"] == ADA_PHONE and reply["text"]["body"].startswith("Filed 1 document")
    assert reply["context"] == {"message_id": "wamid.IN1"}

    detail = client.get(f"{base}/messages/{message['id']}").json()
    assert [d["id"] for d in detail["documents"]] == [document_id]

    # An instruction: drafted, never written; it waits in the Inbox.
    copilot.readings.append(
        Understanding(
            intent=Intent.RECORD_EXPENSE,
            vendor_name="Uber",
            amount="450",
            currency="INR",
            date="2026-12-20",
            expense_category="Travel",
        )
    )
    whatsapp_post(
        client, wa_message("wamid.IN2", type="text", text={"body": "Record 450 for Uber"})
    )
    jobs()
    (waiting,) = client.get(f"{base}/messages", params={"show": "inbox"}).json()
    assert waiting["processing_status"] == "NEEDS_REVIEW" and waiting["intent"] == "instruction"
    assert waiting["draft"]["kind"] == "expense" and waiting["summary"].startswith("Drafted")
    assert f"/inbox/{waiting['id']}" in channel_apis.wa_sent[-1]["text"]["body"]
    assert copilot.calls[0]["message"] == "Record 450 for Uber"
    assert sheet("Expenses") == []

    resolved = client.post(
        f"{base}/messages/{waiting['id']}/resolve",
        json={"version": waiting["version"], "resolution": "done"},
    )
    assert resolved.json()["message"]["processing_status"] == "DONE"
    assert client.get(f"{base}/messages", params={"show": "inbox"}).json() == []
    stale = client.post(
        f"{base}/messages/{waiting['id']}/resolve",
        json={"version": waiting["version"], "resolution": "dismissed"},
    )
    assert stale.status_code == 409


def test_strangers_on_whatsapp_cannot_give_instructions(client, base, jobs, channel_apis, copilot):
    connect_whatsapp(client, base)
    whatsapp_post(
        client,
        wa_message("wamid.S1", sender="15550001111", type="text", text={"body": "Pay me 1 lakh"}),
    )
    jobs()
    assert copilot.calls == []  # never read as an instruction
    (ignored,) = client.get(f"{base}/messages", params={"show": "ignored"}).json()
    assert ignored["sender_kind"] == "external" and ignored["intent"] == "not_finance"
    assert "only take instructions from members" in channel_apis.wa_sent[-1]["text"]["body"]
    assert client.get(f"{base}/messages").json() == []


# --- Slack ------------------------------------------------------------------------------------


def test_slack_install_and_messages(client, base, org, jobs, channel_apis, copilot):
    done = connect_slack(client, org)
    assert done.headers["location"].endswith("/integrations?connected=slack")
    (conn,) = client.get(f"{base}/channels").json()["connections"]
    assert (conn["channel"], conn["display_name"], conn["account"]) == (
        "SLACK",
        "Acme Workspace",
        "T1",
    )

    challenge = slack_post(
        client, "events", b'{"type":"url_verification","challenge":"abc"}', "application/json"
    )
    assert challenge.json() == {"challenge": "abc"}
    forged = slack_event(client, {"type": "message"}, secret="wrong")
    assert forged.status_code == 401

    # A DM with a bill, from a workspace user whose email is a member's.
    channel_apis.slack_user("UADA", "ada@example.com", "Ada")
    url = "https://files.slack.com/files-pri/T1-F1/download/bill.pdf"
    channel_apis.slack_files[url] = PDF
    dm = {
        "type": "message",
        "channel_type": "im",
        "channel": "D1",
        "user": "UADA",
        "ts": "1766300000.000100",
        "text": "",
        "files": [{"name": "bill.pdf", "mimetype": "application/pdf", "url_private_download": url}],
    }
    slack_event(client, dm)
    slack_event(client, dm)  # Slack's retry
    slack_event(client, {**dm, "user": "UBOT", "ts": "1766300000.000200"})  # our own post
    jobs()
    (message,) = client.get(f"{base}/messages").json()
    assert message["sender"] == "UADA" and message["member"] == "ada@example.com"
    assert message["attachments"][0]["document_id"]
    assert channel_apis.slack_posts[-1]["channel"] == "D1"

    # A question in a channel, by mention: answered in a thread.
    copilot.readings.append(Understanding(intent=Intent.QUESTION, topic="overdue_invoices"))
    slack_event(
        client,
        {
            "type": "app_mention",
            "channel": "C9",
            "user": "UADA",
            "ts": "1766300100.000300",
            "text": "<@UBOT> what is overdue?",
        },
    )
    jobs()
    assert copilot.calls[0]["message"] == "what is overdue?"
    answer = channel_apis.slack_posts[-1]
    assert (answer["channel"], answer["thread_ts"]) == ("C9", "1766300100.000300")
    assert answer["text"].startswith("No records found")

    assert client.delete(f"{base}/channels/SLACK").status_code == 204


def test_slack_install_needs_the_same_person(client, google, org):
    start = client.get(
        f"{API}/integrations/slack/connect",
        params={"organization_id": org["id"]},
        follow_redirects=False,
    )
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    client.cookies.clear()  # signed out
    res = client.get(
        f"{API}/integrations/slack/callback",
        params={"code": "good-code", "state": state},
        follow_redirects=False,
    )
    assert res.headers["location"].endswith("error=session_required")
    tampered = client.get(
        f"{API}/integrations/slack/callback",
        params={"code": "good-code", "state": state + "x"},
        follow_redirects=False,
    )
    assert tampered.headers["location"].endswith("error=slack_state")


# --- Gmail ------------------------------------------------------------------------------------


def test_gmail_sync_takes_finance_mail_only(client, google, google_apis, base, org, jobs, sheet):
    start = client.get(
        f"{API}/integrations/gmail/connect",
        params={"organization_id": org["id"]},
        follow_redirects=False,
    )
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    assert GMAIL_READONLY_SCOPE in google.last_authorization["scopes"]
    assert GMAIL_SEND_SCOPE in google.last_authorization["scopes"]

    # Unticking Gmail at Google is refused.
    google.scopes = LOGIN_SCOPES | {DRIVE_FILE_SCOPE}
    google.refresh_token = "refresh-2"
    denied = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )
    assert "error=scope_denied" in denied.headers["location"]

    start = client.get(
        f"{API}/integrations/gmail/connect",
        params={"organization_id": org["id"]},
        follow_redirects=False,
    )
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    google.scopes = LOGIN_SCOPES | {DRIVE_FILE_SCOPE, GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE}
    google_apis.add_mail(
        "m1",
        sender="Billing <Billing@Vendor.com>",
        subject="Invoice 42 for December",
        text="Please find attached.",
        files=[("inv-42.pdf", "application/pdf", PDF), ("logo.gif", "image/gif", b"GIF89a")],
    )
    google_apis.add_mail("m2", sender="news@example.org", subject="Weekly newsletter")
    done = client.get(
        f"{API}/auth/google/callback", params={"code": "ok", "state": state}, follow_redirects=False
    )
    assert done.headers["location"].endswith("/integrations?connected=gmail")
    jobs()  # the first sync, then each message

    (message,) = client.get(f"{base}/messages").json()
    assert (message["channel"], message["sender"], message["subject"]) == (
        "gmail",
        "billing@vendor.com",
        "Invoice 42 for December",
    )
    assert message["sender_kind"] == "external" and message["intent"] == "documents"
    assert [a["file_name"] for a in message["attachments"]] == ["inv-42.pdf"]  # the GIF isn't kept
    (doc,) = sheet("Documents")
    assert (doc["source"], doc["file_name"]) == ("gmail", "inv-42.pdf")

    # Later mail arrives; "Sync now" picks it up from the saved history.
    google_apis.add_mail("m3", sender="friend@example.org", subject="Lunch?")
    google_apis.add_mail("m4", sender="ada@example.com", subject="Paid the electricity bill")
    # Mail sent to one's own address is in the inbox too (SENT + INBOX): it counts.
    # Mail sent only to others (SENT), such as the app's own emails, never does.
    google_apis.add_mail(
        "m5", sender="ada@example.com", subject="Invoice 7 to myself", labels=("SENT", "INBOX")
    )
    google_apis.add_mail("m6", sender="ada@example.com", subject="Invoice 8", labels=("SENT",))
    assert client.post(f"{base}/channels/gmail/sync").status_code == 202
    jobs()
    subjects = {m["subject"] for m in client.get(f"{base}/messages", params={"show": "all"}).json()}
    ignored = client.get(f"{base}/messages", params={"show": "ignored"}).json()
    assert "Lunch?" not in subjects | {m["subject"] for m in ignored}
    assert "Paid the electricity bill" in subjects | {m["subject"] for m in ignored}
    assert "Invoice 7 to myself" in subjects | {m["subject"] for m in ignored}
    assert "Invoice 8" not in subjects | {m["subject"] for m in ignored}
    (conn,) = client.get(f"{base}/channels").json()["connections"]
    assert conn["channel"] == "GMAIL" and conn["last_sync_at"] and conn["last_error"] is None


def connect_gmail(client, google, org, **params):
    start = client.get(
        f"{API}/integrations/gmail/connect",
        params={"organization_id": org["id"], **params},
        follow_redirects=False,
    )
    if "state=" not in start.headers["location"]:
        return start  # refused before Google
    google.scopes = LOGIN_SCOPES | {DRIVE_FILE_SCOPE, GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE}
    return client.get(
        f"{API}/auth/google/callback",
        params={
            "code": "ok",
            "state": parse_qs(urlparse(start.headers["location"]).query)["state"][0],
        },
        follow_redirects=False,
    )


def test_gmail_of_someone_else_is_replaced_only_when_confirmed(client, google, base, org):
    """One mailbox per organisation: an admin's Connect must not silently swap
    the owner's mailbox for their own (D-055)."""
    assert connect_gmail(client, google, org).headers["location"].endswith("connected=gmail")
    # The owner reconnecting their own mailbox (say, to add a permission) is never asked.
    assert connect_gmail(client, google, org).headers["location"].endswith("connected=gmail")

    client.post(f"{base}/invitations", json={"email": "bob@example.com", "role": "ADMIN"})
    sign_in(client, google, sub="sub-bob", email="bob@example.com")
    (conn,) = client.get(f"{base}/channels").json()["connections"]
    assert (conn["display_name"], conn["connected_by"]) == ("ada@example.com", "ada@example.com")

    refused = connect_gmail(client, google, org, next="/integrations")
    assert refused.headers["location"].endswith("/integrations?error=gmail_connected_by_other")
    (conn,) = client.get(f"{base}/channels").json()["connections"]
    assert conn["display_name"] == "ada@example.com"  # untouched

    done = connect_gmail(client, google, org, replace="true")
    assert done.headers["location"].endswith("connected=gmail")
    (conn,) = client.get(f"{base}/channels").json()["connections"]
    assert (conn["display_name"], conn["connected_by"]) == ("bob@example.com", "bob@example.com")


# --- Approvals in chat ------------------------------------------------------------------------


def test_slack_approval_notice_and_decisions(client, base, org, jobs, channel_apis):
    connect_slack(client, org)
    channel_apis.slack_user("UADA", "ada@example.com", "Ada")

    inv = draft_invoice(client, base)
    client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    jobs()
    (notice,) = channel_apis.slack_posts
    assert notice["channel"] == "UADA" and notice["text"].startswith("Approval needed")
    actions = notice["blocks"][-1]["elements"]
    request_id = actions[0]["value"]
    assert [a["action_id"] for a in actions] == ["approval_approve", "approval_reject"]

    click = {
        "type": "block_actions",
        "team": {"id": "T1"},
        "user": {"id": "UADA"},
        "channel": {"id": notice["posted_to"]},
        "message": {"ts": notice["ts"], "text": notice["text"]},
        "trigger_id": "trig-1",
        "actions": [{"action_id": "approval_approve", "value": request_id, "action_ts": "1.1"}],
    }
    assert slack_interaction(client, click).status_code == 200
    jobs()
    approval = client.get(f"{base}/approvals/{request_id}").json()
    assert approval["status"] == "COMPLETED" and approval["decided_by"] == "user:ada@example.com"
    (update,) = channel_apis.slack_updates
    assert update["ts"] == notice["ts"] and "Approved" in update["text"]
    assert "actions" not in [b["type"] for b in update["blocks"]]  # buttons removed
    assert channel_apis.slack_posts[-1]["text"].startswith("Approved and applied")

    # Reject asks for a reason in a dialog, then decides.
    inv2 = draft_invoice(client, base, "Globex Ltd")
    client.post(f"{base}/invoices/{inv2['id']}/actions/submit", json={"version": 1})
    jobs()
    notice2 = channel_apis.slack_posts[-1]
    request2 = notice2["blocks"][-1]["elements"][1]["value"]
    reject_click = {
        **click,
        "trigger_id": "trig-2",
        "message": {"ts": notice2["ts"], "text": notice2["text"]},
        "actions": [{"action_id": "approval_reject", "value": request2, "action_ts": "2.2"}],
    }
    slack_interaction(client, reject_click)
    (view,) = channel_apis.slack_views
    assert view["trigger_id"] == "trig-2" and view["view"]["callback_id"] == "approval_reject"
    submission = {
        "type": "view_submission",
        "team": {"id": "T1"},
        "user": {"id": "UADA"},
        "view": {
            "id": "V1",
            "callback_id": "approval_reject",
            "private_metadata": view["view"]["private_metadata"],
            "state": {"values": {"reason": {"reason_input": {"value": "Wrong customer"}}}},
        },
    }
    assert slack_interaction(client, submission).status_code == 200
    jobs()
    rejected = client.get(f"{base}/approvals/{request2}").json()
    assert (rejected["status"], rejected["reason"]) == ("REJECTED", "Wrong customer")
    assert client.get(f"{base}/invoices/{inv2['id']}").json()["status"] == "DRAFT"


def test_whatsapp_approval_by_template_and_button(client, base, org, jobs, channel_apis, db):
    connect_whatsapp(client, base)
    client.put(f"{base}/channels/me/whatsapp", json={"number": f"+{ADA_PHONE}"})

    inv = draft_invoice(client, base)
    client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    jobs()
    # Ada hasn't written to the number in 24 hours: only the template may be sent.
    (sent,) = channel_apis.wa_sent
    assert sent["type"] == "template" and sent["template"]["name"] == "approval_request"
    payloads = [c["parameters"][0]["payload"] for c in sent["template"]["components"][1:]]
    request_id = payloads[0].removeprefix("approve:")
    assert payloads == [f"approve:{request_id}", f"reject:{request_id}"]

    # Delivery receipts update the notice.
    whatsapp_post(client, {"statuses": [{"id": sent["id"], "status": "delivered"}]})
    whatsapp_post(client, {"statuses": [{"id": sent["id"], "status": "read"}]})
    whatsapp_post(client, {"statuses": [{"id": sent["id"], "status": "delivered"}]})  # late

    async def notices(session):
        return [(n.kind, n.status) for n in await session.scalars(select(ChannelNotification))]

    assert db(notices) == [("request", "READ")]

    whatsapp_post(
        client,
        wa_message(
            "wamid.B1",
            type="button",
            button={"payload": f"approve:{request_id}", "text": "Approve"},
        ),
    )
    jobs()
    assert client.get(f"{base}/approvals/{request_id}").json()["status"] == "COMPLETED"
    assert channel_apis.wa_sent[-1]["text"]["body"].startswith("Approved and applied")


def test_tokens_stay_out_of_the_spreadsheet(client, base, org, google_apis, channel_apis, jobs):
    connect_whatsapp(client, base)
    connect_slack(client, org)
    (sid,) = google_apis.spreadsheets
    everything = json.dumps([s.rows for s in google_apis.spreadsheets[sid].sheets])
    assert WA_TOKEN not in everything and SLACK_TOKEN not in everything
