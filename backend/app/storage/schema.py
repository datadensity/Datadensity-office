"""The layout of each organisation's "LedgerPilot Finance DB" spreadsheet (plan §3.2).

Rules (decisions.md D-015):
- The repository finds columns by header name, so users may reorder columns.
- Schema changes only ever ADD tabs or columns; the provisioner appends them to
  existing spreadsheets ("repair"). Never rename or remove a column here; add a
  new one and migrate data in code. Bump SCHEMA_VERSION when you add anything.
- Every business tab starts with the common record fields and ends with the
  audit fields and `row_hash` (manual-edit detection).
"""

from dataclasses import dataclass

# History: 1 initial · 2 line_set_id on invoices/expenses and their items, Expenses.reference
# · 3 Documents.extraction, processing_error, processed_at
# · 4 Approvals.operation, summary, fingerprint, submitted_at, executed_at, execution_error,
#   attempts, history
# · 5 Messages: the unified channel message (Phase 8); Documents.message_id
# · 6 AccountingSync.entity_version, external_number, attempts, failures, history (Phase 10)
SCHEMA_VERSION = 6
SPREADSHEET_TITLE = "LedgerPilot Finance DB"
FOLDER_NAME_PREFIX = "LedgerPilot"
PROTECTION_DESCRIPTION = "Managed by LedgerPilot. Edits here may be overwritten or flagged."

ROW_HASH = "row_hash"
COMMON_HEAD = ("id", "organization_id", "version", "status", "source", "external_id")
COMMON_TAIL = ("created_at", "updated_at", ROW_HASH)


@dataclass(frozen=True)
class TabSchema:
    name: str
    columns: tuple[str, ...]
    # Fixed IDs make provisioning requests deterministic (and testable).
    sheet_id: int
    hidden: bool = False

    @property
    def data_columns(self) -> tuple[str, ...]:
        """Columns covered by the row hash."""
        return tuple(c for c in self.columns if c != ROW_HASH)


def _tab(name: str, sheet_id: int, *fields: str) -> TabSchema:
    return TabSchema(name, COMMON_HEAD + fields + COMMON_TAIL, sheet_id)


_LINE_ITEM = (
    "position",
    "description",
    "quantity",
    "unit_price",
    "tax_rate",
    "line_subtotal",
    "line_tax",
    "line_total",
)

TABS: tuple[TabSchema, ...] = (
    _tab("Organizations", 101, "name", "base_currency", "timezone"),
    _tab("Users", 102, "email", "name", "role"),
    _tab(
        "Customers",
        103,
        "name",
        "email",
        "phone",
        "billing_address",
        "tax_id",
        "currency",
        "payment_terms_days",
        "notes",
    ),
    _tab(
        "Vendors",
        104,
        "name",
        "email",
        "phone",
        "address",
        "tax_id",
        "currency",
        "payment_terms_days",
        "notes",
    ),
    _tab(
        "Invoices",
        105,
        "invoice_number",
        "customer_id",
        "issue_date",
        "due_date",
        "currency",
        "subtotal",
        "tax_total",
        "total",
        "amount_paid",
        "notes",
        "document_id",
        "line_set_id",
    ),
    _tab("InvoiceItems", 106, "invoice_id", "line_set_id", *_LINE_ITEM),
    _tab(
        "Expenses",
        107,
        "vendor_id",
        "expense_date",
        "category",
        "description",
        "currency",
        "subtotal",
        "tax_total",
        "total",
        "payment_status",
        "document_id",
        "line_set_id",
        "reference",
    ),
    _tab("ExpenseItems", 108, "expense_id", "line_set_id", *_LINE_ITEM),
    _tab(
        "Documents",
        109,
        "file_name",
        "mime_type",
        "size_bytes",
        "sha256",
        "drive_file_id",
        "category",
        "processing_status",
        "linked_entity",
        "linked_id",
        "extraction",
        "processing_error",
        "processed_at",
        "message_id",
    ),
    _tab(
        "Messages",
        110,
        "channel",
        "sender",
        "subject",
        "content",
        "thread_id",
        "received_at",
        "attachment_count",
        "processing_status",
        "sender_name",
        "sender_kind",
        "member",
        "attachments",
        "intent",
        "summary",
        "reply",
        "draft",
        "reply_to",
        "processing_error",
        "processed_at",
        "record_entity",
        "record_id",
    ),
    _tab(
        "Approvals",
        111,
        "entity",
        "entity_id",
        "entity_version",
        "proposed_by",
        "payload",
        "decision",
        "decided_by",
        "decided_at",
        "reason",
        "operation",
        "summary",
        "fingerprint",
        "submitted_at",
        "executed_at",
        "execution_error",
        "attempts",
        "history",
    ),
    _tab(
        "AccountingSync",
        112,
        "provider",
        "entity",
        "entity_id",
        "external_ref",
        "sync_status",
        "last_error",
        "synced_at",
        "entity_version",
        "external_number",
        "attempts",
        "failures",
        "history",
    ),
    _tab("AuditLog", 113, "actor", "action", "entity", "entity_id", "entity_version", "changes"),
    _tab(
        "Jobs",
        114,
        "job_type",
        "payload",
        "attempts",
        "last_error",
        "run_after",
        "finished_at",
    ),
)

META_TAB = TabSchema("_Meta", ("key", "value"), 199, hidden=True)

ALL_TABS: tuple[TabSchema, ...] = (*TABS, META_TAB)
TAB_BY_NAME = {t.name: t for t in ALL_TABS}
AUDIT_TAB = TAB_BY_NAME["AuditLog"]
