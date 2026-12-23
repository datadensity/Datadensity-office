"""The Drive folder layout (D-044): rules, and the pass that makes Drive match."""

from datetime import timedelta
from uuid import uuid4

import pytest

from app.documents.extraction import DocumentType
from app.finance.drive_layout import Books, folder_name, plan
from app.models.contacts import Customer, Vendor
from app.models.documents import Document, DocumentStatus, LinkedEntity, ProcessingStatus
from app.models.expenses import Expense
from app.services.maintenance import drive_events
from tests.support import API, setup_org
from tests.test_documents_api import PDF, bill

LINE = {"description": "Consulting", "quantity": "2", "unit_price": "1500", "tax_rate": "18"}
FOLDER = "application/vnd.google-apps.folder"

# --- Rules ------------------------------------------------------------------------------


def _doc(**fields) -> Document:
    base = {
        "organization_id": uuid4(),
        "file_name": "x.pdf",
        "mime_type": "application/pdf",
        "size_bytes": 1,
        "sha256": "0" * 64,
        "drive_file_id": f"f-{uuid4().hex[:6]}",
    }
    return Document.model_validate(base | fields)


def test_folder_names_are_safe_for_drive_and_sync_clients():
    assert folder_name('Acme / "Labs": *Pvt*. ', "Customer") == "Acme Labs Pvt"
    assert folder_name("...", "Vendor") == "Vendor"
    assert len(folder_name("x" * 300, "Vendor")) == 100


def test_where_each_document_goes():
    org = uuid4()
    seatwell = Vendor.model_validate({"organization_id": org, "name": "Seatwell"})
    with_vendor = Expense.model_validate(
        {
            "organization_id": org,
            "expense_date": "2026-12-05",
            "category": "Other",
            "vendor_id": seatwell.id,
            "line_set_id": uuid4(),
            "currency": "INR",
            "subtotal": "100",
            "tax_total": "0",
            "total": "100",
        }
    )
    without = with_vendor.model_copy(update={"id": uuid4(), "vendor_id": None})
    docs = {
        "new": _doc(),
        "read": _doc(processing_status=ProcessingStatus.NEEDS_REVIEW),
        "other": _doc(processing_status=ProcessingStatus.NEEDS_REVIEW, category=DocumentType.OTHER),
        "archived": _doc(status=DocumentStatus.ARCHIVED),
        "vendor": _doc(linked_entity=LinkedEntity.EXPENSE, linked_id=with_vendor.id),
        "misc": _doc(linked_entity=LinkedEntity.EXPENSE, linked_id=without.id),
        "gone": _doc(linked_entity=LinkedEntity.EXPENSE, linked_id=uuid4()),
    }
    layout = plan(Books(list(docs.values()), [], [with_vendor, without], [], [seatwell]))
    where = {k: layout.documents[d.drive_file_id].key for k, d in docs.items()}
    assert where == {
        "new": "inbox",
        "read": "inbox",
        "other": "other",
        "archived": "other",
        "vendor": f"vendor:{seatwell.id}",
        "misc": "miscellaneous",
        "gone": "other",
    }
    # Only parties with something to file get a folder.
    assert [f.key for f in layout.folders][-1] == f"vendor:{seatwell.id}"
    assert not any(f.key.startswith("customer:") for f in layout.folders)


def test_customers_without_filed_invoices_get_no_folder():
    acme = Customer.model_validate({"organization_id": uuid4(), "name": "Acme"})
    assert plan(Books([], [], [], [acme], [])).invoices == []


# --- The pass, end to end -----------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_settling(monkeypatch):
    monkeypatch.setattr(drive_events, "SETTLE", timedelta(0))


@pytest.fixture
def base(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return f"{API}/organizations/{org['id']}"


def folders(google_apis) -> dict[str, dict]:
    """Folder key -> Drive file, for the folders the pass made."""
    return {
        f["appProperties"]["ledgerpilot_folder"]: f
        for f in google_apis.files.values()
        if f["mimeType"] == FOLDER and "ledgerpilot_folder" in f["appProperties"]
    }


def uploaded(google_apis, name: str) -> str:
    [file_id] = [i for i, f in google_apis.files.items() if f["name"] == name]
    return file_id


def parent(google_apis, file_id: str) -> str:
    return google_apis.files[file_id]["parents"][0]


def test_documents_move_as_they_are_read_and_linked(client, base, google_apis, jobs, reader):
    reader.results.append(bill())
    doc = client.post(f"{base}/documents", files={"file": ("bill.pdf", PDF, "application/pdf")})
    file_id = uploaded(google_apis, "bill.pdf")
    jobs()  # read, then arranged
    made = folders(google_apis)
    assert {"inbox", "customers", "vendors", "miscellaneous", "other", "backups"} <= set(made)
    assert made["inbox"]["name"] == "Inbox"
    assert parent(google_apis, file_id) == made["inbox"]["id"]

    vendor = client.post(f"{base}/vendors", json={"name": "Seatwell"}).json()
    line = {"description": "Chairs", "quantity": "1", "unit_price": "100"}
    expense = client.post(
        f"{base}/expenses",
        json={
            "expense_date": "2026-12-05",
            "category": "Other",
            "vendor_id": vendor["id"],
            "lines": [line],
        },
    ).json()
    version = client.get(f"{base}/documents/{doc.json()['id']}").json()["document"]["version"]
    linked = client.post(
        f"{base}/documents/{doc.json()['id']}/link",
        json={"entity": "expense", "record_id": expense["id"], "version": version},
    )
    assert linked.status_code == 200, linked.text
    jobs()
    seatwell = folders(google_apis)[f"vendor:{vendor['id']}"]
    assert seatwell["name"] == "Seatwell"
    assert seatwell["parents"] == [folders(google_apis)["vendors"]["id"]]
    assert parent(google_apis, file_id) == seatwell["id"]

    # Renaming the vendor renames its folder; nothing is duplicated.
    renamed = client.put(
        f"{base}/vendors/{vendor['id']}",
        json={"name": "Seatwell India", "version": vendor["version"]},
    )
    assert renamed.status_code == 200, renamed.text
    jobs()
    renamed = folders(google_apis)[f"vendor:{vendor['id']}"]
    assert renamed["id"] == seatwell["id"] and renamed["name"] == "Seatwell India"
    assert (
        sum(1 for f in google_apis.files.values() if f["mimeType"] == FOLDER)
        == len(folders(google_apis)) + 1
    )  # + the organisation's own folder


def test_files_a_person_moved_elsewhere_stay_put(client, base, google_apis, jobs, reader):
    reader.results.append(bill())
    client.post(f"{base}/documents", files={"file": ("bill.pdf", PDF, "application/pdf")})
    file_id = uploaded(google_apis, "bill.pdf")
    google_apis.files[file_id]["parents"] = ["my-own-folder"]
    jobs()
    assert parent(google_apis, file_id) == "my-own-folder"


def test_approved_invoices_get_a_pdf_in_the_customer_folder(client, base, google_apis, jobs):
    customer = client.post(f"{base}/customers", json={"name": "Acme Pvt Ltd"}).json()
    inv = client.post(
        f"{base}/invoices",
        json={"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [LINE]},
    ).json()
    jobs()
    pdfs = lambda: [  # noqa: E731
        f for f in google_apis.files.values() if "ledgerpilot_invoice_id" in f["appProperties"]
    ]
    assert pdfs() == []  # drafts aren't filed

    v = inv["version"]
    for action in ("submit", "approve"):
        res = client.post(f"{base}/invoices/{inv['id']}/actions/{action}", json={"version": v})
        assert res.status_code == 200, res.text
        v = res.json()["version"]
    jobs()
    [pdf] = pdfs()
    acme = folders(google_apis)[f"customer:{customer['id']}"]
    assert acme["name"] == "Acme Pvt Ltd" and pdf["parents"] == [acme["id"]]
    assert pdf["name"].endswith(".pdf") and google_apis.contents[pdf["id"]].startswith(b"%PDF")

    uploads = google_apis.count("POST", "/upload/drive/v3/files")
    jobs()
    client.post(f"{base}/backups")  # any change queues a pass; the PDF is current
    jobs()
    assert google_apis.count("POST", "/upload/drive/v3/files") == uploads
    assert google_apis.count("PATCH", f"/upload/drive/v3/files/{pdf['id']}") == 0

    paid = client.post(
        f"{base}/invoices/{inv['id']}/payments", json={"amount": "3540", "version": v}
    )
    assert paid.status_code == 200, paid.text
    jobs()
    [again] = pdfs()
    assert again["id"] == pdf["id"]  # refreshed in place, same link
    assert google_apis.count("PATCH", f"/upload/drive/v3/files/{pdf['id']}") == 1


def test_backups_go_into_the_backups_folder(client, base, google_apis, jobs):
    backup = client.post(f"{base}/backups").json()
    jobs()
    copy_id = backup["url"].rsplit("/", 1)[1]
    assert parent(google_apis, copy_id) == folders(google_apis)["backups"]["id"]


def test_names_in_the_sheet_follow_renames(client, base, google_apis, jobs):
    from app.storage.codec import header_keys

    def invoice_rows():
        (sid,) = [s for s in google_apis.spreadsheets if s in live_ids(client)]
        header, *body = google_apis.sheet(sid, "Invoices").rows
        return [dict(zip(header_keys(header), r, strict=False)) for r in body if any(r)]

    customer = client.post(f"{base}/customers", json={"name": "Acme"}).json()
    client.post(
        f"{base}/invoices",
        json={"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [LINE]},
    )
    assert invoice_rows()[0]["customer_name"] == "Acme"

    renamed = client.put(
        f"{base}/customers/{customer['id']}",
        json={"name": "Acme Labs", "version": customer["version"]},
    )
    assert renamed.status_code == 200, renamed.text
    jobs()
    assert invoice_rows()[0]["customer_name"] == "Acme Labs"


def live_ids(client) -> set[str]:
    return {
        o["spreadsheet_url"].rsplit("/", 1)[1] for o in client.get(f"{API}/organizations").json()
    }
