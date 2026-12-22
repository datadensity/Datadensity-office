"""The pure parts of the channels: intake rules, signatures, payload parsing,
notices and Gmail message parsing."""

import base64
import json
import uuid
from datetime import UTC, datetime

from app.channels import notices, payloads
from app.channels.rules import (
    clean_slack_text,
    gmail_relevant,
    is_document,
    mentions_finance,
    valid_whatsapp_number,
    whatsapp_number,
)
from app.integrations.gmail import parse_message
from app.integrations.signatures import (
    meta_signature,
    meta_signature_valid,
    slack_signature,
    slack_signature_valid,
)
from app.models.approvals import ApprovalRequest, ApprovalStatus, Operation
from app.models.messages import Message, Source

RID = uuid.UUID("11111111-2222-3333-4444-555555555555")


def request(**fields) -> ApprovalRequest:
    base = {
        "organization_id": uuid.uuid4(),
        "operation": Operation.APPROVE_INVOICE,
        "entity": "invoice",
        "entity_id": uuid.uuid4(),
        "entity_version": 2,
        "fingerprint": "f",
        "summary": "Invoice INV-00001 · Acme · INR 3540.00",
        "payload": {},
        "proposed_by": "user:ada@example.com",
        "submitted_at": datetime(2026, 12, 21, tzinfo=UTC),
        "id": RID,
    }
    return ApprovalRequest(**(base | fields))


# --- Rules ------------------------------------------------------------------------------------


def test_documents_and_finance_words():
    assert is_document("bill.PDF", "application/octet-stream")
    assert is_document("scan", "image/jpeg") and not is_document("logo.gif", "image/gif")
    assert mentions_finance("Invoice #42 attached") and mentions_finance("Your GST receipts")
    assert not mentions_finance("Billy's birthday") and not mentions_finance("Lunch on Friday?")


def test_gmail_takes_documents_members_and_finance_subjects():
    assert gmail_relevant(subject="Hello", has_document=True, from_member=False)
    assert gmail_relevant(subject="Hello", has_document=False, from_member=True)
    assert gmail_relevant(subject="Payment reminder", has_document=False, from_member=False)
    assert not gmail_relevant(subject="Weekly newsletter", has_document=False, from_member=False)


def test_whatsapp_numbers_and_slack_text():
    assert whatsapp_number("+91 98765-43210") == "919876543210"
    assert valid_whatsapp_number("+1 (555) 000-1111")
    assert not valid_whatsapp_number("0123 4567") and not valid_whatsapp_number("12")
    assert clean_slack_text("<@U0BOT> record 450 for Uber") == "record 450 for Uber"


# --- Signatures -------------------------------------------------------------------------------


def test_slack_signatures_expire_and_bind_the_body():
    sig = slack_signature("s3cret", "1700000000", b"body")
    assert slack_signature_valid(
        "s3cret", timestamp="1700000000", body=b"body", signature=sig, now=1700000100
    )
    assert not slack_signature_valid(
        "s3cret", timestamp="1700000000", body=b"other", signature=sig, now=1700000100
    )
    assert not slack_signature_valid(  # a replay ten minutes later
        "s3cret", timestamp="1700000000", body=b"body", signature=sig, now=1700000600
    )
    assert not slack_signature_valid("", timestamp="1700000000", body=b"body", signature=sig)


def test_meta_signatures():
    sig = meta_signature("app-secret", b'{"a":1}')
    assert meta_signature_valid("app-secret", body=b'{"a":1}', header=sig)
    assert not meta_signature_valid("app-secret", body=b'{"a":2}', header=sig)
    assert not meta_signature_valid("app-secret", body=b'{"a":1}', header=None)


# --- Slack payloads ---------------------------------------------------------------------------


def test_slack_messages_for_the_app_only():
    dm = {"type": "message", "channel_type": "im", "channel": "D1", "user": "U1", "ts": "1.5"}
    m = payloads.slack_message("T1", {**dm, "text": "hi"}, "UBOT")
    assert m is not None and m.external_id == "slack:T1:D1:1.5" and m.reply_to["thread_ts"] == ""
    assert payloads.slack_message("T1", {**dm, "user": "UBOT"}, "UBOT") is None
    assert payloads.slack_message("T1", {**dm, "bot_id": "B1"}, "UBOT") is None
    assert payloads.slack_message("T1", {**dm, "subtype": "message_changed"}, "UBOT") is None
    assert payloads.slack_message("T1", {**dm, "channel_type": "channel"}, "UBOT") is None
    mention = {"type": "app_mention", "channel": "C1", "user": "U1", "ts": "2.5", "text": "x"}
    reply = payloads.slack_message("T1", mention, "UBOT")
    assert reply is not None and reply.reply_to == {"channel": "C1", "thread_ts": "2.5"}


def test_slack_buttons_and_dialogs():
    click = {
        "type": "block_actions",
        "team": {"id": "T1"},
        "user": {"id": "U1"},
        "channel": {"id": "D1"},
        "message": {"ts": "9.9", "text": "Approval needed: Invoice X\nSubmitted by ada"},
        "trigger_id": "trig",
        "actions": [{"action_id": notices.APPROVE_ACTION, "value": str(RID), "action_ts": "1"}],
    }
    approve = payloads.slack_interaction(click)
    assert isinstance(approve, payloads.SlackDecision)
    assert (approve.decision, approve.request_id, approve.reply_to["thread_ts"]) == (
        "approve",
        RID,
        "9.9",
    )
    click["actions"][0]["action_id"] = notices.REJECT_ACTION
    dialog = payloads.slack_interaction(click)
    assert isinstance(dialog, payloads.SlackRejectDialog) and dialog.summary == "Invoice X"
    submitted = payloads.slack_interaction(
        {
            "type": "view_submission",
            "team": {"id": "T1"},
            "user": {"id": "U1"},
            "view": {
                "callback_id": notices.REJECT_VIEW,
                "private_metadata": dialog.private_metadata,
                "state": {"values": {"reason": {"reason_input": {"value": " Duplicate "}}}},
            },
        }
    )
    assert isinstance(submitted, payloads.SlackDecision)
    assert (submitted.decision, submitted.reason, submitted.reply_to["channel"]) == (
        "reject",
        "Duplicate",
        "D1",
    )
    click["actions"][0]["value"] = "not-a-uuid"
    assert payloads.slack_interaction(click) is None


# --- WhatsApp payloads ------------------------------------------------------------------------


def test_whatsapp_messages_and_buttons():
    image = {
        "from": "919800000000",
        "id": "wamid.1",
        "timestamp": "1766300000",
        "type": "image",
        "image": {"id": "M1", "mime_type": "image/png", "caption": "Taxi"},
    }
    m = payloads.whatsapp_message(image, {"919800000000": "Ravi"})
    assert m is not None and m.sender_name == "Ravi" and m.content == "Taxi"
    assert (m.attachments[0].file_name, m.attachments[0].ref) == ("photo.png", "M1")
    assert payloads.whatsapp_message({**image, "type": "sticker"}, {}) is None

    pressed = {"type": "interactive", "interactive": {"button_reply": {"id": f"reject:{RID}"}}}
    assert payloads.whatsapp_decision(pressed) == ("reject", RID)
    template = {"type": "button", "button": {"payload": f"approve:{RID}"}}
    assert payloads.whatsapp_decision(template) == ("approve", RID)
    assert payloads.whatsapp_decision({"type": "button", "button": {"payload": "hello"}}) is None


# --- Notices ----------------------------------------------------------------------------------


def test_notice_texts():
    pending = request()
    link = notices.approval_link("https://app.test/", RID)
    assert link == f"https://app.test/approvals/{RID}"
    assert notices.request_text(pending, link).startswith("Approval needed: Invoice INV-00001")
    rejected = request(
        status=ApprovalStatus.REJECTED, decided_by="user:bob@example.com", reason="Wrong rate"
    )
    assert notices.outcome_line(rejected) == "Rejected by bob@example.com: Wrong rate."
    buttons = notices.slack_request_blocks(pending, link)[-1]["elements"]
    assert [b["value"] for b in buttons] == [str(RID), str(RID)]
    assert notices.whatsapp_buttons(pending)[0] == (f"approve:{RID}", "Approve")


# --- Gmail ------------------------------------------------------------------------------------


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_gmail_message_parsing():
    body = {
        "id": "m1",
        "threadId": "t1",
        "labelIds": ["INBOX"],
        "internalDate": "1766300000000",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "From", "value": '"Vendor Billing" <Billing@Vendor.com>'},
                {"name": "Subject", "value": "Invoice 42"},
            ],
            "parts": [
                {
                    "mimeType": "multipart/alternative",
                    "parts": [
                        {"mimeType": "text/html", "body": {"data": _b64("<p>Hi &amp; bye</p>")}},
                    ],
                },
                {
                    "mimeType": "application/pdf",
                    "filename": "inv.pdf",
                    "body": {"attachmentId": "A1", "size": 10},
                },
            ],
        },
    }
    m = parse_message(body)
    assert (m.from_address, m.from_name, m.subject) == (
        "billing@vendor.com",
        "Vendor Billing",
        "Invoice 42",
    )
    assert m.text == "Hi & bye" and m.attachments[0].attachment_id == "A1"
    assert m.received_at == datetime(2025, 12, 21, 6, 53, 20, tzinfo=UTC)


def test_messages_keep_their_attachment_count():
    m = Message(
        organization_id=uuid.uuid4(),
        channel=Source.SLACK,
        external_id="slack:T:C:1",
        sender="U1",
        received_at=datetime.now(UTC),
        attachments=[{"file_name": "a.pdf"}, {"file_name": "b.pdf"}],
    )
    assert m.attachment_count == 2
    assert json.loads(m.model_dump_json())["attachment_count"] == 2
