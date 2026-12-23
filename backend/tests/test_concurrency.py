"""Concurrency (plan §11): the same request, or competing requests, arriving at once.

Requests run truly concurrently: an `httpx.AsyncClient` on the app's own event
loop (the TestClient portal) sends them with `asyncio.gather`, so they
interleave at every await (database, fake Google, locks). Each test states the
one outcome that must hold however they interleave.
"""

import asyncio
from collections import Counter
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import func, select

from app.db.models import Job
from app.integrations.signatures import meta_signature
from app.storage.codec import header_keys
from tests.conftest import WHATSAPP_APP_SECRET
from tests.support import API, setup_org
from tests.test_channels_api import ADA_PHONE, PDF, connect_whatsapp, wa_message

LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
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


@pytest.fixture
def together(client, app):
    """`together([(method, url, kwargs), ...])` sends every request at once, as
    the signed-in user, and returns the responses in order."""

    def run(requests: list[tuple[str, str, dict[str, Any]]]) -> list[httpx.Response]:
        async def go() -> list[httpx.Response]:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
                cookies=dict(client.cookies),
            ) as ac:
                return list(
                    await asyncio.gather(*(ac.request(m, u, **kw) for m, u, kw in requests))
                )

        return client.portal.call(go)

    return run


def customer(client, base) -> str:
    res = client.post(f"{base}/customers", json={"name": "Acme Pvt Ltd"})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def invoice_body(customer_id: str) -> dict[str, Any]:
    return {"customer_id": customer_id, "issue_date": "2026-12-01", "lines": [LINE]}


def test_simultaneous_invoices_get_distinct_numbers(client, base, together, sheet):
    cid = customer(client, base)
    responses = together([("POST", f"{base}/invoices", {"json": invoice_body(cid)})] * 8)

    assert [r.status_code for r in responses] == [201] * 8
    numbers = [r.json()["invoice_number"] for r in responses]
    assert len(set(numbers)) == 8
    rows = sheet("Invoices")
    assert sorted(r["invoice_number"] for r in rows) == sorted(numbers)
    assert len(sheet("InvoiceItems")) == 8


def test_one_idempotency_key_creates_one_invoice(client, base, together, sheet):
    cid = customer(client, base)
    request = (
        "POST",
        f"{base}/invoices",
        {"json": invoice_body(cid), "headers": {"Idempotency-Key": "k-1"}},
    )
    responses = together([request] * 5)

    assert {r.status_code for r in responses} == {201}
    assert len({r.json()["id"] for r in responses}) == 1
    assert len(sheet("Invoices")) == 1 and len(sheet("InvoiceItems")) == 1


def test_competing_edits_one_wins(client, base, together, sheet):
    cid = customer(client, base)
    inv = client.post(f"{base}/invoices", json=invoice_body(cid)).json()
    edits = [
        (
            "PUT",
            f"{base}/invoices/{inv['id']}",
            {"json": invoice_body(cid) | {"version": 1, "notes": f"edit {i}"}},
        )
        for i in range(5)
    ]
    responses = together(edits)

    codes = Counter(r.status_code for r in responses)
    assert codes == {200: 1, 409: 4}, [r.text for r in responses]
    winner = next(r.json() for r in responses if r.status_code == 200)
    (row,) = sheet("Invoices")
    assert (row["version"], row["notes"]) == ("2", winner["notes"])


def test_multiple_approval_attempts_apply_once(client, base, together, sheet, jobs):
    cid = customer(client, base)
    inv = client.post(f"{base}/invoices", json=invoice_body(cid)).json()
    client.post(f"{base}/invoices/{inv['id']}/actions/submit", json={"version": 1})
    (item,) = client.get(f"{base}/approvals").json()

    responses = together(
        [("POST", f"{base}/approvals/{item['id']}/approve", {"json": {"version": 1}})] * 4
    )
    codes = Counter(r.status_code for r in responses)
    assert codes == {200: 1, 409: 3}, [r.text for r in responses]

    final = client.get(f"{base}/invoices/{inv['id']}").json()
    assert (final["status"], final["version"]) == ("APPROVED", 3)
    (request,) = sheet("Approvals")
    assert request["status"] == "COMPLETED"


def test_duplicate_uploads_keep_one_document(client, base, together, sheet, google_apis):
    url = f"{base}/documents"
    responses = together(
        [("POST", url, {"files": {"file": ("bill.pdf", PDF, "application/pdf")}})] * 4
    )

    codes = Counter(r.status_code for r in responses)
    assert codes == {201: 1, 409: 3}, [r.text for r in responses]
    assert len(sheet("Documents")) == 1
    stored = [f for f in google_apis.files.values() if f["name"] == "bill.pdf"]
    assert len([f for f in stored if not f["trashed"]]) == 1


def test_duplicate_webhook_delivery_is_one_message(
    client, base, together, jobs, channel_apis, sheet, db
):
    connect_whatsapp(client, base)
    client.put(f"{base}/channels/me/whatsapp", json={"number": f"+{ADA_PHONE}"})
    channel_apis.media["MEDIA1"] = ("application/pdf", PDF)
    body = whatsapp_body(
        wa_message(
            "wamid.DUP",
            type="document",
            document={"id": "MEDIA1", "filename": "uber.pdf", "mime_type": "application/pdf"},
        )
    )
    headers = {
        "content-type": "application/json",
        "x-hub-signature-256": meta_signature(WHATSAPP_APP_SECRET, body),
    }
    responses = together(
        [("POST", f"{API}/webhooks/whatsapp", {"content": body, "headers": headers})] * 5
    )
    assert {r.status_code for r in responses} == {200}

    async def count(session):
        return await session.scalar(
            select(func.count()).select_from(Job).where(Job.kind == "process_message")
        )

    assert db(count) == 1
    jobs()
    assert len(client.get(f"{base}/messages").json()) == 1
    assert len(sheet("Messages")) == 1 and len(sheet("Documents")) == 1


def whatsapp_body(value: dict[str, Any]) -> bytes:
    import json

    from tests.fake_channel_apis import PHONE_NUMBER_ID

    return json.dumps(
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
