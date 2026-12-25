"""The layout of each organisation's "Datadensity office Finance DB" spreadsheet (plan §3.2).

Rules (decisions.md D-015):
- The repository finds columns by header name, so users may reorder columns.
- Schema changes only ever ADD tabs or columns; the provisioner appends them to
  existing spreadsheets ("repair"). Never rename or remove a column here; add a
  new one and migrate data in code. Bump SCHEMA_VERSION when you add anything.
- Every business tab starts with the common record fields and ends with the
  audit fields and `row_hash` (manual-edit detection).
- Headers are shown as labels ("Invoice number" for `invoice_number`, D-045);
  `column_key` turns either form back into the key.
- Only `shown` columns are visible; the rest (ids, versions, row hashes) stay
  in the sheet for the app but are hidden. A tab with nothing shown is hidden.
"""

from dataclasses import dataclass

# History: 1 initial · 2 line_set_id on invoices/expenses and their items, Expenses.reference
# · 3 Documents.extraction, processing_error, processed_at
# · 4 Approvals.operation, summary, fingerprint, submitted_at, executed_at, execution_error,
#   attempts, history
# · 5 Messages: the unified channel message (Phase 8); Documents.message_id
# · 6 AccountingSync.entity_version, external_number, attempts, failures, history (Phase 10)
# · 7 Invoices.customer_name, Expenses.vendor_name; Organizations, Users, Jobs tabs dropped
# · 8 BankAccounts and BankTransactions (D-047)
# · 9 Employees (D-048)
# · 10 Reimbursements (D-049)
# · 11 Employees.monthly_gross and exit fields (D-050)
# · 12 PayrollRuns, Payslips; Employees.opening_tax_year, opening_gross, opening_tds (D-051)
SCHEMA_VERSION = 12
# Bump to re-apply colours, column visibility, labels and tab order to every sheet.
STYLE_VERSION = 2  # 2: black text everywhere
SPREADSHEET_TITLE = "Datadensity office Finance DB"
FOLDER_NAME_PREFIX = "Datadensity office"
PROTECTION_DESCRIPTION = "Managed by Datadensity office. Edits here may be overwritten or flagged."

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
    shown: tuple[str, ...] = ()  # visible columns, in schema order

    @property
    def is_hidden(self) -> bool:
        return self.hidden or not self.shown

    @property
    def data_columns(self) -> tuple[str, ...]:
        """Columns covered by the row hash."""
        return tuple(c for c in self.columns if c != ROW_HASH)


def _tab(name: str, sheet_id: int, *fields: str, shown: tuple[str, ...] = ()) -> TabSchema:
    columns = COMMON_HEAD + fields + COMMON_TAIL
    unknown = set(shown) - set(columns)
    assert not unknown, f"{name}: shown columns not in the tab: {unknown}"
    return TabSchema(name, columns, sheet_id, shown=shown)


UPPER_WORDS = {"id": "ID", "ifsc": "IFSC", "pan": "PAN", "tds": "TDS", "bsr": "BSR", "hra": "HRA"}


def column_label(key: str) -> str:
    """`invoice_number` -> "Invoice number"; `tax_id` -> "Tax ID"."""
    words = [UPPER_WORDS.get(w, w) for w in key.split("_")]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def column_key(header: str) -> str:
    """A header cell, label or key, back to the key."""
    return header.strip().lower().replace(" ", "_")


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
    # Visible, in this order: the finance data.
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
        "customer_name",
        shown=(
            "status",
            "invoice_number",
            "issue_date",
            "due_date",
            "currency",
            "subtotal",
            "tax_total",
            "total",
            "amount_paid",
            "notes",
            "customer_name",
        ),
    ),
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
        "vendor_name",
        shown=(
            "status",
            "expense_date",
            "category",
            "description",
            "currency",
            "subtotal",
            "tax_total",
            "total",
            "payment_status",
            "reference",
            "vendor_name",
        ),
    ),
    _tab(
        "BankTransactions",
        121,
        "account_id",
        "account_name",
        "transaction_date",
        "kind",
        "direction",
        "amount",
        "currency",
        "invoice_id",
        "expense_id",
        "transfer_id",
        "party",
        "reference",
        "description",
        "void_reason",
        shown=(
            "status",
            "account_name",
            "transaction_date",
            "kind",
            "direction",
            "amount",
            "currency",
            "party",
            "reference",
            "description",
        ),
    ),
    _tab(
        "BankAccounts",
        120,
        "name",
        "kind",
        "bank_name",
        "account_number",
        "ifsc",
        "currency",
        "opening_balance",
        "opening_date",
        "is_default",
        "notes",
        shown=(
            "status",
            "name",
            "kind",
            "bank_name",
            "account_number",
            "ifsc",
            "currency",
            "opening_balance",
            "opening_date",
            "notes",
        ),
    ),
    _tab(
        "Employees",
        122,
        "employee_code",
        "name",
        "designation",
        "department",
        "joining_date",
        "email",
        "phone",
        "date_of_birth",
        "gender",
        "blood_group",
        "father_or_spouse_name",
        "current_address",
        "permanent_address",
        "emergency_contact_name",
        "emergency_contact_relation",
        "emergency_contact_phone",
        "pan",
        "aadhaar_last4",
        "bank_account_name",
        "bank_account_number",
        "bank_ifsc",
        "drive_folder_id",
        "photo_file_id",
        "aadhaar_front_file_id",
        "aadhaar_back_file_id",
        "pan_file_id",
        "id_card_file_id",
        "joining_letter_file_id",
        "onboarded_at",
        "consent_at",
        "policies_accepted_at",
        "policies_version",
        "welcome_status",
        "welcome_sent_at",
        "welcome_error",
        "notes",
        "monthly_gross",
        "exit_reason",
        "resignation_date",
        "last_working_day",
        "exit_note",
        "exit_recorded_at",
        "exited_at",
        "relieving_letter_file_id",
        "relieving_status",
        "relieving_sent_at",
        "relieving_error",
        "opening_tax_year",
        "opening_gross",
        "opening_tds",
        shown=(
            "status",
            "employee_code",
            "name",
            "designation",
            "department",
            "joining_date",
            "email",
            "phone",
            "exit_reason",
            "last_working_day",
        ),
    ),
    _tab(
        "Reimbursements",
        123,
        "claim_number",
        "employee_id",
        "employee_code",
        "employee_name",
        "expense_date",
        "category",
        "description",
        "amount",
        "currency",
        "receipt_file_id",
        "no_receipt_reason",
        "submitted_at",
        "decided_at",
        "decided_by",
        "decision_note",
        "expense_id",
        "paid_at",
        "payment_reference",
        shown=(
            "status",
            "claim_number",
            "employee_code",
            "employee_name",
            "expense_date",
            "category",
            "description",
            "amount",
            "currency",
            "decided_by",
            "decision_note",
            "paid_at",
        ),
    ),
    _tab(
        "PayrollRuns",
        124,
        "month",
        "tax_year",
        "employee_count",
        "total_gross",
        "total_tds",
        "total_net",
        "currency",
        "tds_due_date",
        "approved_at",
        "approved_by",
        "salary_expense_id",
        "tds_expense_id",
        "paid_at",
        "payment_reference",
        "challan_bsr_code",
        "challan_serial",
        "challan_date",
        "challan_amount",
        "challan_recorded_at",
        "note",
        shown=(
            "status",
            "month",
            "employee_count",
            "total_gross",
            "total_tds",
            "total_net",
            "currency",
            "tds_due_date",
            "approved_by",
            "paid_at",
            "challan_bsr_code",
            "challan_serial",
            "challan_date",
            "challan_amount",
        ),
    ),
    _tab(
        "Payslips",
        125,
        "run_id",
        "month",
        "employee_id",
        "employee_code",
        "employee_name",
        "designation",
        "pan",
        "monthly_gross",
        "days_in_month",
        "employed_days",
        "unpaid_days",
        "paid_days",
        "basic",
        "hra",
        "special",
        "additions",
        "gross",
        "tds_computed",
        "tds_mode",
        "tds_reason",
        "tds",
        "tds_status",
        "net",
        "ytd_gross",
        "ytd_tds",
        "projected_annual_gross",
        "projected_annual_tax",
        "months_left",
        "tax_table",
        "payslip_file_id",
        "email_status",
        "email_error",
        "emailed_at",
        shown=(
            "month",
            "employee_code",
            "employee_name",
            "paid_days",
            "gross",
            "tds",
            "tds_status",
            "tds_reason",
            "net",
        ),
    ),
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
        shown=(
            "name",
            "email",
            "phone",
            "billing_address",
            "tax_id",
            "currency",
            "payment_terms_days",
            "notes",
        ),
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
        shown=(
            "name",
            "email",
            "phone",
            "address",
            "tax_id",
            "currency",
            "payment_terms_days",
            "notes",
        ),
    ),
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
        shown=("file_name", "category", "processing_status", "linked_entity", "created_at"),
    ),
    # Hidden: what the app keeps for itself.
    _tab("InvoiceItems", 106, "invoice_id", "line_set_id", *_LINE_ITEM),
    _tab("ExpenseItems", 108, "expense_id", "line_set_id", *_LINE_ITEM),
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
)

# Tabs earlier versions made that hold nothing: removed when empty, else hidden.
RETIRED_TABS = ("Organizations", "Users", "Jobs")
# Their sheet IDs may still exist in older spreadsheets: never give them to a new tab.
RETIRED_SHEET_IDS = frozenset({101, 102, 114})

META_TAB = TabSchema("_Meta", ("key", "value"), 199, hidden=True)

ALL_TABS: tuple[TabSchema, ...] = (*TABS, META_TAB)
TAB_BY_NAME = {t.name: t for t in ALL_TABS}
AUDIT_TAB = TAB_BY_NAME["AuditLog"]
