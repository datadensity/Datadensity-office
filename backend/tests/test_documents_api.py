"""Documents end to end: upload → Drive → job → (fake) AI → review → record → link."""

import pytest

from app.documents.extraction import DocumentType, ExtractedLine, Extraction, ReadError
from app.storage.codec import header_keys
from tests.support import API, setup_org

PDF = b"%PDF-1.7\n% a bill\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}/documents"


@pytest.fixture
def finance(org):
    return f"{API}/organizations/{org['id']}"


def bill(**fields) -> Extraction:
    return Extraction.model_validate(
        {
            "document_type": DocumentType.PURCHASE_INVOICE,
            "summary": "Office chairs from Seatwell",
            "vendor_name": "Seatwell",
            "document_number": "SW-1001",
            "issue_date": "2026-12-05",
            "due_date": "2026-12-20",
            "currency": "INR",
            "subtotal": "10000.00",
            "tax_total": "1800.00",
            "total": "11800.00",
            "line_items": [
                ExtractedLine(
                    description="Chair",
                    quantity="4",
                    unit_price="2500",
                    tax_rate="18",
                    amount="11800",
                )
            ],
            "expense_category": "Equipment and hardware",
        }
        | fields
    )


def upload(client, base, content=PDF, name="bill.pdf", mime="application/pdf"):
    return client.post(base, files={"file": (name, content, mime)})


def test_upload_stores_the_file_in_drive_and_queues_it(client, base, org, google_apis, sheet_rows):
    res = upload(client, base)
    assert res.status_code == 201, res.text
    doc = res.json()
    assert doc["processing_status"] == "QUEUED" and doc["file_name"] == "bill.pdf"
    assert doc["mime_type"] == "application/pdf" and doc["size_bytes"] == len(PDF)

    drive_file = next(f for f in google_apis.files.values() if f["name"] == "bill.pdf")
    assert google_apis.contents[drive_file["id"]] == PDF
    folder = next(f for f in google_apis.files.values() if f["mimeType"].endswith("folder"))
    assert drive_file["parents"] == [folder["id"]]
    (row,) = sheet_rows("Documents")
    assert row["drive_file_id"] == drive_file["id"] and row["processing_status"] == "QUEUED"
    assert row["sha256"] and "%PDF" not in "".join(row.values())  # never the file itself

    listed = client.get(base).json()
    assert [d["id"] for d in listed] == [doc["id"]]
    file = client.get(f"{base}/{doc['id']}/file")
    assert file.content == PDF and file.headers["content-type"] == "application/pdf"
    assert file.headers["x-content-type-options"] == "nosniff"


def test_upload_rejects_bad_files_and_duplicates(client, base):
    bad = upload(client, base, b"MZ\x90\x00", "virus.pdf")
    assert bad.status_code == 422 and "PDF, JPEG or PNG" in bad.json()["error"]["message"]

    first = upload(client, base).json()
    again = upload(client, base, name="copy.pdf")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "duplicate_document"
    assert again.json()["error"]["details"]["document_id"] == first["id"]


def test_processing_reads_the_document_and_proposes_an_expense(
    client, base, finance, jobs, reader, org
):
    reader.results.append(bill())
    doc = upload(client, base).json()
    assert jobs() == 1
    assert reader.calls == [("application/pdf", len(PDF), org["name"])]

    detail = client.get(f"{base}/{doc['id']}").json()
    assert detail["document"]["processing_status"] == "NEEDS_REVIEW"
    assert detail["document"]["category"] == "purchase_invoice"
    assert detail["document"]["counterparty"] == "Seatwell"
    assert detail["extraction"]["total"] == "11800.00"
    issues = {i["code"] for i in detail["review"]["issues"]}
    assert issues == {"new_vendor"}
    proposal = detail["proposal"]
    assert proposal["kind"] == "expense"
    assert proposal["values"]["vendor_id"] is None
    assert proposal["values"]["vendor_name"] == "Seatwell"

    # The person creates the vendor, then the expense from the proposal.
    vendor = client.post(f"{finance}/vendors", json={"name": "Seatwell"}).json()
    detail = client.get(f"{base}/{doc['id']}").json()
    values = detail["proposal"]["values"]
    assert values["vendor_id"] == vendor["id"]
    body = {k: v for k, v in values.items() if k != "vendor_name"} | {"document_id": doc["id"]}
    expense = client.post(f"{finance}/expenses", json=body)
    assert expense.status_code == 201, expense.text
    expense = expense.json()
    assert expense["total"] == "11800.00" and expense["document_id"] == doc["id"]
    assert expense["source"] == "document"

    detail = client.get(f"{base}/{doc['id']}").json()
    assert detail["document"]["processing_status"] == "LINKED"
    assert detail["linked"] == {"entity": "expense", "id": expense["id"], "label": "SW-1001"}
    assert detail["proposal"] is None

    # One document, one record.
    twice = client.post(f"{finance}/expenses?allow_duplicate=true", json=body)
    assert twice.status_code == 409
    assert "already linked" in twice.json()["error"]["message"]


def test_sales_invoice_document_becomes_an_invoice(client, base, finance, jobs, reader):
    customer = client.post(f"{finance}/customers", json={"name": "Globex"}).json()
    reader.results.append(
        bill(
            document_type=DocumentType.SALES_INVOICE,
            vendor_name="Acme Labs",
            customer_name="Globex Ltd",
            document_number="INV-0500",
        )
    )
    doc = upload(client, base).json()
    jobs()
    proposal = client.get(f"{base}/{doc['id']}").json()["proposal"]
    assert proposal["kind"] == "invoice"
    assert proposal["values"]["customer_id"] == customer["id"]
    body = {k: v for k, v in proposal["values"].items() if k != "customer_name"}
    invoice = client.post(f"{finance}/invoices", json=body | {"document_id": doc["id"]})
    assert invoice.status_code == 201, invoice.text
    assert invoice.json()["invoice_number"] == "INV-0500"
    assert invoice.json()["document_id"] == doc["id"]
    linked = client.get(f"{base}/{doc['id']}").json()["linked"]
    assert linked["entity"] == "invoice" and linked["label"] == "INV-0500"


def test_failures_are_recorded_and_can_be_retried(client, base, jobs, reader, settings):
    reader.results.append(ReadError("The AI service is busy.", retryable=True))
    doc = upload(client, base).json()
    jobs()
    retrying = client.get(f"{base}/{doc['id']}").json()["document"]
    assert retrying["processing_status"] == "QUEUED"
    assert retrying["processing_error"] == "The AI service is busy."

    reader.results.append(ReadError("The AI declined to read this document.", retryable=False))
    client.post(f"{base}/{doc['id']}/reprocess")  # a person retries now
    jobs()  # the earlier job is not due yet; the new request joined it (same key)
    # Make the backed-off job due and run it.
    from sqlalchemy import update

    from app.db.models import Job

    async def due(db):
        await db.execute(update(Job).values(run_after=Job.created_at))

    run_db(settings, due)
    jobs()
    failed = client.get(f"{base}/{doc['id']}").json()["document"]
    assert failed["processing_status"] == "FAILED"
    assert failed["processing_error"] == "The AI declined to read this document."
    assert [d["id"] for d in client.get(base, params={"show": "inbox"}).json()] == [doc["id"]]

    reader.results.append(bill())
    assert client.post(f"{base}/{doc['id']}/reprocess").json()["processing_status"] == "QUEUED"
    jobs()
    assert client.get(f"{base}/{doc['id']}").json()["document"]["processing_status"] == (
        "NEEDS_REVIEW"
    )


def test_archive_restore_and_manual_link(client, base, finance, jobs, reader):
    reader.results.append(bill())
    doc = upload(client, base).json()
    jobs()
    doc = client.get(f"{base}/{doc['id']}").json()["document"]

    archived = client.post(f"{base}/{doc['id']}/archive", json={"version": doc["version"]})
    assert archived.json()["status"] == "ARCHIVED"
    assert client.get(base).json() == []
    assert len(client.get(base, params={"show": "archived"}).json()) == 1
    stale = client.post(f"{base}/{doc['id']}/restore", json={"version": doc["version"]})
    assert stale.status_code == 409
    restored = client.post(
        f"{base}/{doc['id']}/restore", json={"version": archived.json()["version"]}
    ).json()

    line = {"description": "Chairs", "quantity": "1", "unit_price": "100"}
    expense = client.post(
        f"{finance}/expenses",
        json={"expense_date": "2026-12-05", "category": "Other", "lines": [line]},
    ).json()
    linked = client.post(
        f"{base}/{doc['id']}/link",
        json={"entity": "expense", "record_id": expense["id"], "version": restored["version"]},
    )
    assert linked.status_code == 200, linked.text
    assert linked.json()["linked_id"] == expense["id"]
    assert client.get(f"{finance}/expenses/{expense['id']}").json()["document_id"] == doc["id"]
    no_archive = client.post(
        f"{base}/{doc['id']}/archive", json={"version": linked.json()["version"]}
    )
    assert no_archive.status_code == 409


def test_lost_upload_response_does_not_store_the_file_twice(client, base, google_apis):
    google_apis.fail("POST", "/upload/drive/v3/files", after_apply=True)
    res = upload(client, base, PNG, "receipt.png", "image/png")
    assert res.status_code == 201, res.text
    uploads = [f for f in google_apis.files.values() if f["name"] == "receipt.png"]
    assert len(uploads) == 1 and res.json()["mime_type"] == "image/png"


def test_documents_need_membership(client, base, google):
    from tests.support import sign_in

    sign_in(client, google, sub="sub-eve", email="eve@example.com")
    assert client.get(base).status_code == 404


# --- helpers ------------------------------------------------------------------------------


@pytest.fixture
def sheet_rows(google_apis):
    def rows(tab: str) -> list[dict[str, str]]:
        (sid,) = google_apis.spreadsheets
        header, *body = google_apis.sheet(sid, tab).rows
        return [dict(zip(header_keys(header), r, strict=False)) for r in body if any(r)]

    return rows


def run_db(settings, fn):
    import asyncio

    from app.db.session import create_engine, create_session_factory

    async def go():
        engine = create_engine(settings.database_url)
        async with create_session_factory(engine)() as db:
            await fn(db)
            await db.commit()
        await engine.dispose()

    asyncio.run(go())
