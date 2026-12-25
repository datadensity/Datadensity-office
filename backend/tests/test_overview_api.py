"""Overview (plan §9.1): figures, what is waiting, recent activity; approval history filters."""

import asyncio
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.models.documents import Document, ProcessingStatus
from app.models.messages import Message, MessageStatus, Source
from app.services.finance.overview import attention, overview
from tests.support import API, memory_context, setup_org

LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}


@pytest.fixture
def base(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return f"{API}/organizations/{org['id']}"


def submitted_invoice(client, base, customer: str) -> dict:
    c = client.post(f"{base}/customers", json={"name": customer}).json()
    body = {"customer_id": c["id"], "issue_date": "2026-12-01", "lines": [LINE]}
    inv = client.post(f"{base}/invoices", json=body).json()
    res = client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    assert res.json()["status"] == "PENDING_APPROVAL"
    return inv


def request_for(client, base, invoice_id: str) -> dict:
    (item,) = client.get(f"{base}/approvals", params={"entity_id": invoice_id}).json()
    return item


def test_overview_counts_revenue_waiting_work_and_activity(client, base):
    empty = client.get(f"{base}/finance/overview").json()
    assert empty["activity"] == [] and empty["attention"]["inbox"] == 0
    assert Decimal(empty["summary"]["currencies"][0]["invoiced"]) == 0

    first = submitted_invoice(client, base, "Acme Pvt Ltd")
    second = submitted_invoice(client, base, "Globex Ltd")
    assert client.get(f"{base}/finance/attention").json() == {
        "approvals": 2,
        "messages": 0,
        "documents": 0,
        "inbox": 0,
        "reimbursements": 0,
    }

    approve = request_for(client, base, first["id"])
    client.post(f"{base}/approvals/{approve['id']}/approve", json={"version": 1})
    reject = request_for(client, base, second["id"])
    client.post(f"{base}/approvals/{reject['id']}/reject", json={"version": 1, "reason": "Typo"})

    data = client.get(f"{base}/finance/overview").json()
    inr = data["summary"]["currencies"][0]
    # Only the approved invoice is revenue; the rejected one went back to draft.
    figures = (inr["invoiced"], inr["collected"], inr["receivable"])
    assert [Decimal(f) for f in figures] == [Decimal(3540), 0, Decimal(3540)]
    assert data["attention"]["approvals"] == 0

    activity = data["activity"]
    assert activity == sorted(activity, key=lambda a: a["at"], reverse=True)
    details = [a["detail"] for a in activity if a["kind"] == "approval"]
    assert "Rejected by ada@example.com" in details
    assert "Approved by ada@example.com" in details
    assert "Applied to the books" in " ".join(details)
    invoice_titles = {a["title"] for a in activity if a["kind"] == "invoice"}
    assert invoice_titles == {
        f"Invoice {first['invoice_number']} · Acme Pvt Ltd",
        f"Invoice {second['invoice_number']} · Globex Ltd",
    }

    approved = client.get(f"{base}/approvals", params={"group": "approved"}).json()
    rejected = client.get(f"{base}/approvals", params={"group": "rejected"}).json()
    assert [a["id"] for a in approved] == [approve["id"]]
    assert [a["id"] for a in rejected] == [reject["id"]]


def _message(org: uuid.UUID, member: str | None, status: MessageStatus, at: int) -> Message:
    return Message(
        organization_id=org,
        channel=Source.GMAIL,
        sender=member or "someone@outside.example",
        member=member,
        subject=f"Bill {at}",
        received_at=datetime(2026, 12, at, tzinfo=UTC),
        processing_status=status,
    )


def test_members_count_only_their_own_messages_and_ignored_mail_stays_out():
    org = uuid.uuid4()
    manager = memory_context(org)
    member = replace(manager, is_manager=False, actor="user:bob@example.com")

    async def go():
        for m in (
            _message(org, "bob@example.com", MessageStatus.NEEDS_REVIEW, 1),
            _message(org, "ada@example.com", MessageStatus.FAILED, 2),
            _message(org, None, MessageStatus.IGNORED, 3),
        ):
            await manager.messages.create(m)
        await manager.documents.create(
            Document(
                organization_id=org,
                file_name="receipt.pdf",
                mime_type="application/pdf",
                size_bytes=10,
                sha256="x",
                drive_file_id="d",
                processing_status=ProcessingStatus.NEEDS_REVIEW,
            )
        )
        return (
            await attention(manager),
            await attention(member),
            await overview(manager),
            await overview(member),
        )

    mine, theirs, everything, own = asyncio.run(go())
    assert (mine.messages, mine.documents, mine.inbox) == (2, 1, 3)
    assert (theirs.messages, theirs.inbox) == (1, 2)
    kinds = [(a.kind, a.title) for a in everything.activity]
    assert ("message", "Bill 3") not in kinds  # ignored mail is not activity
    assert kinds[:2] == [("document", "receipt.pdf"), ("message", "Bill 2")]
    assert [a.title for a in own.activity if a.kind == "message"] == ["Bill 1"]
