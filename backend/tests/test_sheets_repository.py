"""SheetsRepository against a provisioned (fake) spreadsheet."""

import asyncio
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.core.errors import ConflictError, NotFoundError
from app.models.base import BaseRecord
from app.storage import codec
from app.storage.codec import header_keys
from app.storage.integrity import check_integrity
from app.storage.schema import TAB_BY_NAME
from app.storage.sheets_repository import SpreadsheetNeedsRepair

INVOICES = TAB_BY_NAME["Invoices"]


class Invoice(BaseRecord):
    """Stand-in for the Phase 4 model, mapped onto the Invoices tab."""

    invoice_number: str
    customer_id: uuid.UUID | None = None
    issue_date: date
    total: Decimal
    notes: str | None = None


def new_invoice(ctx, **overrides) -> Invoice:
    fields = {
        "organization_id": ctx.org_id,
        "invoice_number": "INV-001",
        "issue_date": date(2026, 12, 17),
        "total": Decimal("1234.50"),
    }
    return Invoice(**(fields | overrides))


def rows(google_apis, ctx, tab="Invoices"):
    return google_apis.sheet(ctx.spreadsheet_id, tab).rows


def cell(google_apis, ctx, row: int, column: str, tab="Invoices"):
    sheet_rows = rows(google_apis, ctx, tab)
    return sheet_rows[row][header_keys(sheet_rows[0]).index(column)]


def test_round_trip_keeps_exact_values(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        created = await repo.create(new_invoice(ctx, notes='=HYPERLINK("http://evil")'))
        got = await repo.get(ctx.org_id, created.id)
        assert got == created
        assert got.total == Decimal("1234.50")  # not 1234.5
        assert await repo.list(ctx.org_id) == [created]
        return ctx

    ctx = storage(scenario)
    assert cell(google_apis, ctx, 1, "total") == "1234.50"  # stored as text
    assert cell(google_apis, ctx, 1, "notes").startswith("=HYPERLINK")  # literal, not a formula


def test_duplicate_id_is_rejected(storage):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        inv = await repo.create(new_invoice(ctx))
        with pytest.raises(ConflictError):
            await repo.create(inv)

    storage(scenario)


def test_idempotency_key_returns_the_first_record(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        first, second = await asyncio.gather(
            repo.create(new_invoice(ctx), idempotency_key="email-msg-42"),
            repo.create(new_invoice(ctx), idempotency_key="email-msg-42"),
        )
        assert first == second
        return ctx

    ctx = storage(scenario)
    assert len(rows(google_apis, ctx)) == 2  # header + one record


def test_update_checks_version_and_bumps_it(storage):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        inv = await repo.create(new_invoice(ctx))
        updated = await repo.update(
            inv.model_copy(update={"total": Decimal("99.00")}), expected_version=1
        )
        assert updated.version == 2 and updated.created_at == inv.created_at
        assert (await repo.get(ctx.org_id, inv.id)).total == Decimal("99.00")
        with pytest.raises(ConflictError):
            await repo.update(inv.model_copy(update={"total": Decimal("1")}), expected_version=1)

    storage(scenario)


def test_writes_are_audited(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES, actor="user:ada")
        inv = await repo.create(new_invoice(ctx))
        await repo.update(inv.model_copy(update={"total": Decimal("10.00")}), expected_version=1)
        return ctx

    ctx = storage(scenario)
    audit = rows(google_apis, ctx, "AuditLog")
    header = audit[0]
    events = [dict(zip(header_keys(header), r, strict=False)) for r in audit[1:]]
    assert [(e["actor"], e["action"], e["entity"], e["entity_version"]) for e in events] == [
        ("user:ada", "create", "Invoices", "1"),
        ("user:ada", "update", "Invoices", "2"),
    ]
    assert events[1]["changes"] == '{"total":["1234.50","10.00"]}'


def test_columns_are_found_by_name_after_reordering(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        inv = await repo.create(new_invoice(ctx))
        for row in rows(google_apis, ctx):
            row.reverse()  # the user reversed every column
        assert await repo.get(ctx.org_id, inv.id) == inv
        await repo.update(inv.model_copy(update={"invoice_number": "INV-9"}), expected_version=1)
        await repo.create(new_invoice(ctx, invoice_number="INV-2"))
        return ctx

    ctx = storage(scenario)
    assert cell(google_apis, ctx, 1, "invoice_number") == "INV-9"
    assert cell(google_apis, ctx, 2, "invoice_number") == "INV-2"


def test_manual_edits_are_read_but_flagged(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        inv = await repo.create(new_invoice(ctx))
        sheet = rows(google_apis, ctx)
        sheet[1][header_keys(sheet[0]).index("total")] = (
            "2000.00"  # edited by hand in Google Sheets
        )
        assert (await repo.get(ctx.org_id, inv.id)).total == Decimal("2000.00")
        report = {
            r.tab: r for r in await check_integrity(ctx.sheets, ctx.spreadsheet_id, ctx.org_id)
        }
        assert [i.problem for i in report["Invoices"].issues] == [
            "Edited outside Datadensity office"
        ]

    storage(scenario)


def test_bad_rows_are_skipped_and_reported(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        good = await repo.create(new_invoice(ctx))
        bad = await repo.create(new_invoice(ctx, invoice_number="INV-2"))
        sheet = rows(google_apis, ctx)
        sheet[2][header_keys(sheet[0]).index("total")] = "lots"  # unparseable amount
        sheet.append(list(sheet[1]))  # a copied row: duplicate id
        assert [i.id for i in await repo.list(ctx.org_id)] == [good.id, good.id]
        with pytest.raises(ConflictError, match="Duplicate"):
            await repo.get(ctx.org_id, good.id)
        with pytest.raises(NotFoundError):
            await repo.get(ctx.org_id, bad.id)

        report = {
            r.tab: r for r in await check_integrity(ctx.sheets, ctx.spreadsheet_id, ctx.org_id)
        }
        problems = [i.problem for i in report["Invoices"].issues]
        assert "Edited outside Datadensity office" in problems
        assert any(p.startswith("Duplicate id") for p in problems)

    storage(scenario)


def test_other_organisations_rows_are_invisible(storage):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        stranger = await repo.create(new_invoice(ctx, organization_id=uuid.uuid4()))
        assert await repo.list(ctx.org_id) == []
        with pytest.raises(NotFoundError):
            await repo.get(ctx.org_id, stranger.id)

    storage(scenario)


def test_a_lost_write_response_does_not_duplicate_the_row(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        google_apis.fail("PUT", "'Invoices'!A2", status=503, after_apply=True)
        await repo.create(new_invoice(ctx))
        return ctx

    ctx = storage(scenario)
    assert len(rows(google_apis, ctx)) == 2  # header + one row, rewritten in place


def test_a_failed_write_is_retried(storage, google_apis):
    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        google_apis.fail("PUT", "'Invoices'!A2", status=503, times=2)
        await repo.create(new_invoice(ctx))
        return ctx

    ctx = storage(scenario)
    assert len(rows(google_apis, ctx)) == 2


def test_new_rows_start_in_column_a_below_the_last_used_row(storage, google_apis):
    """Google's append guessed the table started at column B once (D-045)."""

    async def scenario(ctx):
        repo = ctx.repo(Invoice, INVOICES)
        await repo.create(new_invoice(ctx))
        rows(google_apis, ctx).append([])  # a blank row a person left
        rows(google_apis, ctx).append(["", "a note in column B"])
        second = await repo.create(new_invoice(ctx, invoice_number="INV-2"))
        return ctx, second

    ctx, second = storage(scenario)
    sheet = rows(google_apis, ctx)
    assert sheet[4][0] == str(second.id)  # row 5, column A
    assert sheet[3][1] == "a note in column B"  # untouched


def test_a_full_tab_grows(storage, google_apis):
    async def scenario(ctx):
        google_apis.sheet(ctx.spreadsheet_id, "Invoices").row_count = 2
        repo = ctx.repo(Invoice, INVOICES)
        await repo.create(new_invoice(ctx))
        await repo.create(new_invoice(ctx, invoice_number="INV-2"))
        return ctx

    ctx = storage(scenario)
    assert len(rows(google_apis, ctx)) == 3
    assert google_apis.sheet(ctx.spreadsheet_id, "Invoices").row_count > 3


def test_missing_columns_ask_for_repair(storage, google_apis):
    async def scenario(ctx):
        header = rows(google_apis, ctx)[0]
        header.pop(header_keys(header).index("total"))
        with pytest.raises(SpreadsheetNeedsRepair):
            await ctx.repo(Invoice, INVOICES).list(ctx.org_id)

    storage(scenario)


def test_model_fields_must_exist_in_the_tab():
    class Wrong(BaseRecord):
        not_a_column: str

    with pytest.raises(ValueError, match="not_a_column"):
        from app.storage.sheets_repository import SheetsRepository

        SheetsRepository(
            sheets=None,
            spreadsheet_id="x",
            tab=INVOICES,
            model=Wrong,  # type: ignore[arg-type]
            write_lock=None,
            idempotency=None,
            actor="t",  # type: ignore[arg-type]
        )


def test_codec_helpers():
    assert [codec.column_letter(i) for i in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]
    assert codec.quote_tab("Bob's") == "'Bob''s'"
    assert codec.row_range("Invoices", 5, 3) == "'Invoices'!A5:C5"
    assert codec.to_cell(None) == "" and codec.to_cell(True) == "true"
    assert codec.to_cell({"b": 1, "a": [1]}) == '{"a":[1],"b":1}'


def test_row_hash_survives_adding_a_column():
    """Schema changes append empty columns (D-015); existing rows must not then
    look hand-edited."""
    from app.storage.schema import TabSchema

    before = TabSchema("T", ("id", "name", "row_hash"), 1)
    after = TabSchema("T", ("id", "name", "new_column", "row_hash"), 1)
    cells = {"id": "1", "name": "Acme"}
    stored = codec.row_hash(before, cells)
    assert not codec.is_manually_edited(after, cells | {"new_column": "", "row_hash": stored})
    assert codec.is_manually_edited(after, cells | {"new_column": "x", "row_hash": stored})
