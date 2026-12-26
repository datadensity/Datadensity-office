"""Platform tables.

These hold what the platform needs to operate, never business records
(invoices, expenses, ... live in each organisation's Google Sheet):

- users, user_sessions       identity and login sessions
- google_credentials         encrypted OAuth refresh tokens (never in Sheets)
- organizations, memberships tenancy, where each tenant's spreadsheet is, and
                             its approval policy
- invitations                teammates invited by email, joined at first sign-in
- idempotency_keys           which record a client's idempotency key created
- jobs                       the background job queue (decisions.md D-023)
- channel_connections        Gmail / Slack / WhatsApp connected to an organisation,
                             with their encrypted tokens (never in Sheets)
- channel_identities         which member a Slack user or WhatsApp number is
- channel_notifications      approval notices sent on a channel, and their delivery
- accounting_connections     Xero (and later others), with encrypted tokens
- spreadsheet_backups        copies of an organisation's spreadsheet in its Drive
- integrity_reports          the latest integrity check of each spreadsheet
- employee_access            onboarding and PIN reset links, portal PINs of employees (D-048;
                             the employee record itself is in the Employees tab)
- employee_sessions          signed-in employee portal sessions (D-049)
- mail_messages, mail_chunks the mail memory: new email of the connected mailbox, split
                             into searchable pieces (D-056; never in Sheets)
- mail_facts                 what the document reader found in emailed documents
- copilot_chats, copilot_chat_messages   each person's copilot conversations (D-057)

Any change here needs a migration in `migrations/versions/`.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    JSON,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utc_now


class Role(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    MEMBER = "MEMBER"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    google_sub: Mapped[str] = mapped_column(String(255), unique=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    name: Mapped[str | None] = mapped_column(String(255))
    picture_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    # Last sign-in or use, at most every few minutes (session_service.TOUCH_EVERY).
    last_seen_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
    last_login_at: Mapped[datetime | None]


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # SHA-256 of the cookie value. The raw token is never stored.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    expires_at: Mapped[datetime]
    # Refreshed at most every few minutes; an idle session ends (SESSION_IDLE_HOURS).
    last_seen_at: Mapped[datetime | None]
    user_agent: Mapped[str | None] = mapped_column(String(512))

    user: Mapped[User] = relationship(lazy="joined")


class GoogleCredential(Base):
    """A user's offline Google grant (Drive / Sheets access)."""

    __tablename__ = "google_credentials"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    google_email: Mapped[str] = mapped_column(String(320))
    encrypted_refresh_token: Mapped[str] = mapped_column(Text)
    scopes: Mapped[str] = mapped_column(Text)  # space-separated, as Google returns them
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    base_currency: Mapped[str] = mapped_column(String(3))
    timezone: Mapped[str] = mapped_column(String(64))
    owner_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Filled by spreadsheet provisioning (Phase 3).
    spreadsheet_id: Mapped[str | None] = mapped_column(String(128))
    spreadsheet_url: Mapped[str | None] = mapped_column(Text)
    drive_folder_id: Mapped[str | None] = mapped_column(String(128))
    # Approval policy (app/approvals/policy.py): who approves, and whether a
    # person may approve what they submitted.
    approvers: Mapped[str] = mapped_column(String(16), default="MANAGERS")
    self_approval: Mapped[bool] = mapped_column(default=True)
    # A weekly copy of the spreadsheet in the organisation's Drive folder (D-036).
    automatic_backups: Mapped[bool] = mapped_column(default=True, server_default=true())
    # What invoices print about the organisation: JSON of `InvoiceProfile` (D-043).
    invoice_profile: Mapped[str | None] = mapped_column(Text)
    # Three letters starting every employee code (D-048), unique across organisations.
    employee_prefix: Mapped[str | None] = mapped_column(String(3), unique=True)
    # Policies shown in the onboarding form and the joining letter's signatory:
    # JSON of `HrProfile` (D-048).
    hr_profile: Mapped[str | None] = mapped_column(Text)
    # Optimistic locking: the ORM issues UPDATE ... WHERE version = <read version>
    # and bumps it, so concurrent writers cannot silently overwrite each other.
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)

    __mapper_args__ = {"version_id_col": version}


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)

    organization: Mapped[Organization] = relationship(lazy="joined")
    user: Mapped[User] = relationship(lazy="joined")


class Invitation(Base):
    """A teammate invited by email. The first sign-in with a verified Google
    account of that address turns it into a membership."""

    __tablename__ = "invitations"
    __table_args__ = (UniqueConstraint("organization_id", "email"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(320), index=True)  # lower-case
    role: Mapped[str] = mapped_column(String(16))
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    expires_at: Mapped[datetime]

    organization: Mapped[Organization] = relationship(lazy="joined")


class IdempotencyKey(Base):
    """Remembers which record a client-supplied idempotency key created."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("organization_id", "key"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    key: Mapped[str] = mapped_column(String(200))
    entity: Mapped[str] = mapped_column(String(64))
    record_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"  # attempts exhausted, or a permanent error


class Job(Base):
    """A unit of background work. Workers claim jobs with a lease, so a job whose
    worker died is picked up again once `locked_until` passes."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_run_after", "status", "run_after"),
        # The database, not a read-then-insert, keeps one active job per key:
        # concurrent enqueues (e.g. a webhook delivered twice at once) collide here.
        Index(
            "uq_jobs_active_dedupe_key",
            "dedupe_key",
            unique=True,
            sqlite_where=text("status IN ('QUEUED', 'RUNNING')"),
            postgresql_where=text("status IN ('QUEUED', 'RUNNING')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(64))
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    payload: Mapped[str] = mapped_column(Text, default="{}")  # JSON
    # At most one queued or running job per key (checked on enqueue).
    dedupe_key: Mapped[str | None] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED)
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=5)
    run_after: Mapped[datetime] = mapped_column(default=utc_now)
    locked_until: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
    finished_at: Mapped[datetime | None]


class Channel(StrEnum):
    GMAIL = "GMAIL"
    SLACK = "SLACK"
    WHATSAPP = "WHATSAPP"


class ConnectionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ERROR = "ERROR"  # the last sync or delivery failed; see last_error


class ChannelConnection(Base):
    """One channel connected to one organisation (decisions.md D-029).

    `external_account` routes incoming webhooks to the organisation: the Gmail
    address, the Slack team id, or the WhatsApp phone number id. Each can be
    connected to one organisation only.
    """

    __tablename__ = "channel_connections"
    __table_args__ = (
        UniqueConstraint("channel", "external_account"),
        UniqueConstraint("organization_id", "channel"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default=ConnectionStatus.ACTIVE)
    external_account: Mapped[str] = mapped_column(String(320))
    display_name: Mapped[str] = mapped_column(String(320))
    # Slack bot token / WhatsApp access token, encrypted. Gmail uses the
    # connecting user's Google grant instead (google_credentials).
    encrypted_secret: Mapped[str | None] = mapped_column(Text)
    settings: Mapped[str] = mapped_column(Text, default="{}")  # JSON, per channel
    connected_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    last_sync_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class ChannelIdentity(Base):
    """A member's address on a channel: a Slack user id (matched by email) or a
    WhatsApp number (added by the member). Instructions are only taken from
    addresses that belong to a member."""

    __tablename__ = "channel_identities"
    __table_args__ = (UniqueConstraint("organization_id", "channel", "address"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(16))
    address: Mapped[str] = mapped_column(String(64))
    # WhatsApp: free-form replies are allowed for 24 hours after a message.
    last_inbound_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)

    user: Mapped[User] = relationship(lazy="joined")


class DeliveryStatus(StrEnum):
    SENT = "SENT"
    DELIVERED = "DELIVERED"
    READ = "READ"
    FAILED = "FAILED"


class ChannelNotification(Base):
    """An approval notice sent on a channel, kept to update it after the
    decision (Slack) and to record delivery receipts (WhatsApp)."""

    __tablename__ = "channel_notifications"
    __table_args__ = (Index("ix_channel_notifications_external_id", "channel", "external_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(16))
    approval_id: Mapped[uuid.UUID] = mapped_column(index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    recipient: Mapped[str] = mapped_column(String(64))  # Slack channel id / WhatsApp number
    kind: Mapped[str] = mapped_column(String(16))  # request | outcome
    external_id: Mapped[str | None] = mapped_column(String(128))  # Slack ts / WhatsApp wamid
    status: Mapped[str] = mapped_column(String(16), default=DeliveryStatus.SENT)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class AccountingConnection(Base):
    """An organisation's accounting software (plan §10; decisions.md D-033).

    One per organisation. `tenant_id` is the organisation inside the provider
    (a Xero tenant); it can be connected to one Datadensity office organisation only.
    Tokens are encrypted. Xero issues a new refresh token at every refresh, so
    the stored one is replaced each time. The external ID mapping and the sync
    log are in the organisation's spreadsheet (AccountingSync tab).
    """

    __tablename__ = "accounting_connections"
    __table_args__ = (UniqueConstraint("provider", "tenant_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), unique=True
    )
    provider: Mapped[str] = mapped_column(String(16))
    tenant_id: Mapped[str] = mapped_column(String(64))
    tenant_name: Mapped[str] = mapped_column(String(320))
    connection_id: Mapped[str] = mapped_column(String(64))  # the provider's app↔tenant link
    status: Mapped[str] = mapped_column(String(16), default=ConnectionStatus.ACTIVE)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text)
    encrypted_access_token: Mapped[str | None] = mapped_column(Text)
    access_expires_at: Mapped[datetime | None]
    settings: Mapped[str] = mapped_column(Text, default="{}")  # JSON: accounts, post_as
    connected_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    last_sync_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class BackupKind(StrEnum):
    MANUAL = "MANUAL"
    AUTOMATIC = "AUTOMATIC"


class SpreadsheetBackup(Base):
    """A copy of an organisation's spreadsheet, made in its Drive folder."""

    __tablename__ = "spreadsheet_backups"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    # Set when retention moved an automatic backup to the Drive bin.
    removed_at: Mapped[datetime | None]


class IntegrityReport(Base):
    """The latest integrity check of an organisation's spreadsheet (one row per
    organisation, replaced by each check)."""

    __tablename__ = "integrity_reports"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    checked_at: Mapped[datetime] = mapped_column(default=utc_now)
    issue_count: Mapped[int] = mapped_column(default=0)
    # [{"tab", "row", "record_id", "problem"}], at most a few hundred.
    issues: Mapped[list[dict[str, object]]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)


class FeedbackKind(StrEnum):
    PROBLEM = "PROBLEM"
    AI_MISTAKE = "AI_MISTAKE"
    IDEA = "IDEA"
    OTHER = "OTHER"


class Feedback(Base):
    """What a pilot user told us from inside the app (Phase 12; D-039). Read by
    the operator with `python -m app.cli feedback`. The message may mention
    financial details, so it is stored here only and never logged."""

    __tablename__ = "feedback"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    # The app path the person was on (no query string), e.g. /documents/abc.
    page: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)


class EmployeeAccess(Base):
    """An employee's onboarding link and portal sign-in (D-048). Only hashes are
    kept: the link token as SHA-256, the PIN as scrypt."""

    __tablename__ = "employee_access"
    __table_args__ = (UniqueConstraint("organization_id", "employee_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    employee_id: Mapped[uuid.UUID]  # the record in the Employees tab
    employee_code: Mapped[str] = mapped_column(String(16), unique=True)
    invite_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    invite_expires_at: Mapped[datetime | None]
    invite_used_at: Mapped[datetime | None]
    pin_hash: Mapped[str | None] = mapped_column(String(128))
    failed_attempts: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None]
    # A manager's PIN reset link (D-049), SHA-256 like the onboarding link.
    pin_reset_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    pin_reset_expires_at: Mapped[datetime | None]
    # Set when an exit is recorded (D-050): 90 days after the last working day.
    # Sign-in and sessions stop at this moment.
    access_ends_at: Mapped[datetime | None]
    active: Mapped[bool] = mapped_column(default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class EmployeeSession(Base):
    """A signed-in employee portal session (D-049). Separate from user sessions:
    it can only reach the portal's own endpoints. The cookie value is stored as
    SHA-256 only."""

    __tablename__ = "employee_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    access_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("employee_access.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    expires_at: Mapped[datetime]
    user_agent: Mapped[str | None] = mapped_column(String(512))


class MailMessage(Base):
    """One item of the company memory (D-056, D-058): an email, a Slack or WhatsApp
    message (or a day of an imported WhatsApp chat), or a document. `gmail_id` is the
    item's key: Gmail's id, or "slack:…", "whatsapp:…", "doc:…" (services/mail_memory)."""

    __tablename__ = "mail_messages"
    __table_args__ = (
        UniqueConstraint("organization_id", "gmail_id"),
        Index("ix_mail_messages_received", "organization_id", "received_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    mailbox: Mapped[str] = mapped_column(String(320))
    gmail_id: Mapped[str] = mapped_column(String(64))
    thread_id: Mapped[str] = mapped_column(String(64))
    sender: Mapped[str] = mapped_column(String(320))
    sender_name: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(500))
    received_at: Mapped[datetime]
    attachment_names: Mapped[str] = mapped_column(Text, default="")  # one per line
    # email | slack | whatsapp | document (mail_memory/query.py SOURCES)
    source: Mapped[str] = mapped_column(String(16), default="email", server_default="email")
    place: Mapped[str] = mapped_column(String(255), default="", server_default="")  # channel, chat
    link: Mapped[str] = mapped_column(String(500), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class MailChunk(Base):
    """A searchable piece of an email: its text or an attachment's. On Postgres with
    pgvector the migration adds an `embedding vector(512)` column and the search
    indexes (MAIL_PG_EXTRAS); elsewhere the vector is kept as JSON here."""

    __tablename__ = "mail_chunks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mail_messages.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    source: Mapped[str] = mapped_column(String(255))  # "email" or the attachment's name
    text: Mapped[str] = mapped_column(Text)
    embedded: Mapped[bool] = mapped_column(default=False)
    embedding_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class MailFact(Base):
    """What the document reader found in a document that came by email: kind,
    counterparty, number, date and amount, so "invoices over 2.5 lakh" is an exact
    filter (D-056). Copied from the Documents tab when the document is read."""

    __tablename__ = "mail_facts"
    __table_args__ = (UniqueConstraint("organization_id", "document_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    gmail_id: Mapped[str] = mapped_column(String(64))
    thread_id: Mapped[str] = mapped_column(String(64))
    document_id: Mapped[uuid.UUID]
    file_name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(32))  # extraction.DocumentType
    counterparty: Mapped[str] = mapped_column(String(500))
    number: Mapped[str] = mapped_column(String(255))
    issue_date: Mapped[date | None]
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(8))
    summary: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(500))
    sender: Mapped[str] = mapped_column(String(320))
    received_at: Mapped[datetime]
    # Found in the text of past mail by rules, not by the document reader (D-058).
    estimated: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class MemoryImport(Base):
    """How far the import of the past has got, per organisation and source (D-058):
    email | slack | records. `cursor` is the importer's own place (JSON); `step`
    counts its saved steps and names the next job."""

    __tablename__ = "memory_imports"
    __table_args__ = (UniqueConstraint("organization_id", "source"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    source: Mapped[str] = mapped_column(String(16))
    account: Mapped[str] = mapped_column(String(320), default="")  # the mailbox or workspace
    state: Mapped[str] = mapped_column(String(16))  # running | done | stopped | full | error
    step: Mapped[int] = mapped_column(default=0)
    cursor: Mapped[str] = mapped_column(Text, default="{}")
    imported: Mapped[int] = mapped_column(default=0)
    reached: Mapped[datetime | None]  # the oldest item so far
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class CopilotChat(Base):
    """One person's conversation with the copilot in one organisation (D-057).
    Private to that person; the title is their first message."""

    __tablename__ = "copilot_chats"
    __table_args__ = (Index("ix_copilot_chats_owner", "organization_id", "user_id", "updated_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now)


class CopilotChatMessage(Base):
    """A turn of a chat: the person's message, the copilot's reply (the API's reply
    body as JSON, with its draft or table), or why it couldn't answer."""

    __tablename__ = "copilot_chat_messages"
    __table_args__ = (Index("ix_copilot_chat_messages_chat", "chat_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("copilot_chats.id", ondelete="CASCADE"))
    position: Mapped[int]
    role: Mapped[str] = mapped_column(String(16))  # user | assistant | error
    text: Mapped[str] = mapped_column(Text)
    reply: Mapped[str | None] = mapped_column(Text)  # JSON: CopilotOut
    saved: Mapped[str | None] = mapped_column(Text)  # JSON: what its draft became
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


# Postgres-only parts of mail_chunks, made by migration 0013 when pgvector is
# available, and not mapped above (the models must work on SQLite too).
MAIL_PG_EXTRAS = frozenset({"embedding", "ix_mail_chunks_embedding", "ix_mail_chunks_tsv"})
