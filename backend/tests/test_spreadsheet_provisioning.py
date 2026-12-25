import uuid

from sqlalchemy import select

from app.db.models import GoogleCredential, Membership, Role, User
from app.storage.schema import (
    ALL_TABS,
    META_TAB,
    PROTECTION_DESCRIPTION,
    SCHEMA_VERSION,
    STYLE_VERSION,
    TABS,
    TabSchema,
    column_label,
)
from tests.support import API, setup_org, sign_in


def url(org):
    return f"{API}/organizations/{org['id']}/spreadsheet"


def provision(client, org):
    return client.post(url(org))


def labels(tab: TabSchema) -> list[str]:
    if tab is META_TAB:
        return list(tab.columns)
    return [column_label(c) for c in tab.columns]


def only_spreadsheet(apis):
    (sid,) = apis.spreadsheets
    return sid


def test_status_before_provisioning(client, google):
    org = setup_org(client, google)
    assert client.get(url(org)).json()["state"] == "not_provisioned"


def test_owner_must_connect_drive_first(client, google):
    org = setup_org(client, google, connect=False)
    assert client.get(url(org)).json()["state"] == "owner_not_connected"
    res = provision(client, org)
    assert res.status_code == 409 and res.json()["error"]["code"] == "owner_not_connected"


def test_provisioning_creates_folder_spreadsheet_and_all_tabs(client, google, google_apis):
    org = setup_org(client, google)
    res = provision(client, org)
    assert res.status_code == 200
    body = res.json()
    assert body["state"] == "ready" and body["issues"] == [] and body["blocking"] == []

    sid = only_spreadsheet(google_apis)
    spreadsheet_file = google_apis.files[sid]
    folder = google_apis.files[spreadsheet_file["parents"][0]]
    assert spreadsheet_file["name"] == "Datadensity office Finance DB"
    assert folder["mimeType"] == "application/vnd.google-apps.folder"
    assert folder["name"] == "Datadensity office — Acme Labs"
    assert body["spreadsheet_url"] == spreadsheet_file["webViewLink"]
    assert body["folder_url"].endswith(folder["id"])

    ss = google_apis.spreadsheets[sid]
    assert [s.title for s in ss.sheets] == [t.name for t in ALL_TABS]  # default Sheet1 removed
    for tab in ALL_TABS:
        sheet = ss.by_title(tab.name)
        assert sheet.rows[0] == labels(tab)
        assert sheet.frozen == 1
        assert sheet.protections == [PROTECTION_DESCRIPTION]
        assert sheet.hidden is tab.is_hidden
        if not tab.is_hidden:
            shown = {i for i, c in enumerate(tab.columns) if c in tab.shown}
            assert sheet.banding_id is not None
            assert sheet.hidden_columns == set(range(len(tab.columns))) - shown
    visible = [s.title for s in ss.sheets if not s.hidden]
    assert visible == [
        "Invoices",
        "Expenses",
        "BankTransactions",
        "BankAccounts",
        "Employees",
        "Reimbursements",
        "PayrollRuns",
        "Payslips",
        "Customers",
        "Vendors",
        "Documents",
    ]
    invoices = ss.by_title("Invoices")
    assert invoices.rows[0][:3] == ["ID", "Organization ID", "Version"]
    assert {invoices.rows[0][i] for i in range(len(invoices.rows[0]))} - {
        invoices.rows[0][i] for i in invoices.hidden_columns
    } >= {"Invoice number", "Customer name", "Total", "Amount paid"}
    assert "Row hash" in [invoices.rows[0][i] for i in invoices.hidden_columns]

    meta = dict(row for row in ss.by_title(META_TAB.name).rows[1:])
    assert meta["organization_id"] == org["id"]
    assert meta["schema_version"] == str(SCHEMA_VERSION)
    assert meta["style_version"] == str(STYLE_VERSION)

    assert (
        client.get(f"{API}/organizations/{org['id']}").json()["spreadsheet_url"]
        == body["spreadsheet_url"]
    )


def test_provisioning_is_idempotent(client, google, google_apis):
    org = setup_org(client, google)
    provision(client, org)
    files_before = dict(google_apis.files)
    assert provision(client, org).json()["state"] == "ready"
    assert google_apis.files == files_before  # no new folder or spreadsheet
    sheet = google_apis.sheet(only_spreadsheet(google_apis), "Invoices")
    assert sheet.protections == [PROTECTION_DESCRIPTION]  # not added twice


def test_repair_restores_missing_tabs_and_columns_without_touching_data(
    client, google, google_apis
):
    org = setup_org(client, google)
    provision(client, org)
    ss = google_apis.spreadsheets[only_spreadsheet(google_apis)]

    ss.sheets.remove(ss.by_title("Vendors"))
    customers = ss.by_title("Customers")
    customers.rows[0] = customers.rows[0][:-3]  # drop the created, updated and row hash headers
    customers.rows.append(["keep-me"])

    status = client.get(url(org)).json()
    assert status["state"] == "needs_repair"
    assert "Missing worksheet 'Vendors'." in status["issues"]
    assert any("Customers" in i and "row_hash" in i for i in status["issues"])

    assert provision(client, org).json()["state"] == "ready"
    assert ss.by_title("Vendors").rows[0] == labels(next(t for t in TABS if t.name == "Vendors"))
    assert customers.rows[0] == labels(next(t for t in TABS if t.name == "Customers"))
    assert customers.rows[1] == ["keep-me"]


def test_reordered_columns_are_fine(client, google, google_apis):
    org = setup_org(client, google)
    provision(client, org)
    header = google_apis.sheet(only_spreadsheet(google_apis), "Invoices").rows[0]
    header.reverse()
    assert client.get(url(org)).json()["state"] == "ready"


def test_trashed_spreadsheet_is_reported_and_recreated(client, google, google_apis):
    org = setup_org(client, google)
    provision(client, org)
    old = only_spreadsheet(google_apis)
    google_apis.files[old]["trashed"] = True

    assert client.get(url(org)).json()["state"] == "missing"
    body = provision(client, org).json()
    assert body["state"] == "ready"
    new = [sid for sid in google_apis.spreadsheets if sid != old]
    assert len(new) == 1 and body["spreadsheet_url"].endswith(new[0])
    # Same folder reused.
    assert google_apis.files[new[0]]["parents"] == google_apis.files[old]["parents"]


def test_spreadsheet_of_another_organisation_is_not_touched(client, google, google_apis):
    org = setup_org(client, google)
    provision(client, org)
    meta = google_apis.sheet(only_spreadsheet(google_apis), "_Meta")
    meta.rows[3][1] = str(uuid.uuid4())  # organization_id row

    status = client.get(url(org)).json()
    assert status["state"] == "conflict"
    assert status["blocking"] == ["This spreadsheet belongs to a different organisation."]
    calls = len(google_apis.calls)
    assert provision(client, org).json()["state"] == "conflict"
    assert not any(m == "POST" for m, _ in google_apis.calls[calls:])  # read-only


def test_only_managers_can_provision(client, google, db):
    org = setup_org(client, google)
    sign_in(client, google, sub="sub-bob", email="bob@example.com")

    async def add_bob(s):
        bob = await s.scalar(select(User).where(User.email == "bob@example.com"))
        s.add(Membership(organization_id=uuid.UUID(org["id"]), user_id=bob.id, role=Role.MEMBER))

    db(add_bob)
    assert provision(client, org).status_code == 403
    # Members can still see the status (using the owner's grant, not theirs).
    assert client.get(url(org)).json()["state"] == "not_provisioned"


def test_revoked_grant_asks_to_reconnect_and_forgets_it(client, google, db):
    org = setup_org(client, google)
    google.dead_grants.add("refresh-1")

    res = provision(client, org)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "google_reauth_required"
    assert db(lambda s: s.scalar(select(GoogleCredential))) is None
    assert client.get(url(org)).json()["state"] == "owner_not_connected"


def test_transient_google_errors_are_retried(client, google, google_apis):
    org = setup_org(client, google)
    google_apis.fail("GET", "/v4/spreadsheets/", status=503, times=2)
    google_apis.fail("POST", ":batchUpdate", status=429, times=1)
    assert provision(client, org).json()["state"] == "ready"


def test_integrity_check_on_clean_spreadsheet(client, google):
    org = setup_org(client, google)
    provision(client, org)
    report = client.post(f"{url(org)}/integrity-check").json()
    assert report["ok"] is True
    assert {t["tab"] for t in report["tabs"]} == {t.name for t in TABS}


def test_older_sheets_get_labels_light_styling_and_lose_empty_tabs(client, google, google_apis):
    """A sheet made before D-045: key headers, empty Organizations / Users tabs,
    and a Jobs tab someone typed into."""
    from tests.fake_google_apis import Sheet

    org = setup_org(client, google)
    provision(client, org)
    ss = google_apis.spreadsheets[only_spreadsheet(google_apis)]
    invoices = ss.by_title("Invoices")
    invoices.rows[0] = list(next(t for t in TABS if t.name == "Invoices").columns)
    invoices.rows.append(["kept"])
    ss.sheets += [
        Sheet(101, "Organizations", rows=[["id", "name"]]),
        Sheet(102, "Users", rows=[["id", "email"]]),
        Sheet(114, "Jobs", rows=[["id"], ["a note"]]),
    ]
    meta = ss.by_title(META_TAB.name)
    meta.rows = [r for r in meta.rows if r and r[0] != "style_version"]

    assert provision(client, org).json()["state"] == "ready"
    assert invoices.rows[0][3] == "Status" and invoices.rows[1] == ["kept"]
    titles = [s.title for s in ss.sheets]
    assert "Organizations" not in titles and "Users" not in titles
    assert ss.by_title("Jobs").hidden  # holds something: hidden, not deleted
    assert [s.title for s in ss.sheets if not s.hidden][0] == "Invoices"


def test_restyling_updates_existing_bands_instead_of_adding_more(client, google, google_apis):
    from app.storage.sheets_client import METADATA_FIELDS

    assert "bandedRanges(bandedRangeId)" in METADATA_FIELDS  # or repair can't see them
    org = setup_org(client, google)
    provision(client, org)
    meta = google_apis.spreadsheets[only_spreadsheet(google_apis)].by_title(META_TAB.name)
    meta.rows = [r for r in meta.rows if r and r[0] != "style_version"]  # an older style
    assert provision(client, org).json()["state"] == "ready"


def test_new_tabs_never_reuse_a_retired_sheet_id():
    """Older spreadsheets may still hold a retired tab (hidden, not deleted), so a
    new tab with its sheet ID would make the upgrade fail."""
    from app.storage.schema import RETIRED_SHEET_IDS

    ids = [t.sheet_id for t in ALL_TABS]
    assert len(ids) == len(set(ids))
    assert not set(ids) & RETIRED_SHEET_IDS
