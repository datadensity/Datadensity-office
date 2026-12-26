"""mail memory: mail_messages, mail_chunks, mail_facts (D-056)

Only adds tables. On Postgres it also tries to turn on pgvector for search by
meaning and adds a full-text index. If the database doesn't allow the
extension, those extras are skipped and the app searches by words (and keeps
vectors as JSON): the migration never fails because of them, so a deploy can't
be stopped by it.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-28
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")

DIMENSIONS = 512  # app/mail_memory/text.py EMBEDDING_DIMENSIONS


def upgrade() -> None:
    op.create_table(
        "mail_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mailbox", sa.String(320), nullable=False),
        sa.Column("gmail_id", sa.String(64), nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("sender", sa.String(320), nullable=False),
        sa.Column("sender_name", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attachment_names", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "gmail_id"),
    )
    op.create_index(
        "ix_mail_messages_received", "mail_messages", ["organization_id", "received_at"]
    )

    op.create_table(
        "mail_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("mail_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedded", sa.Boolean(), nullable=False),
        sa.Column("embedding_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_mail_chunks_organization_id", "mail_chunks", ["organization_id"])
    op.create_index("ix_mail_chunks_message_id", "mail_chunks", ["message_id"])

    op.create_table(
        "mail_facts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("gmail_id", sa.String(64), nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("counterparty", sa.String(500), nullable=False),
        sa.Column("number", sa.String(255), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("sender", sa.String(320), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "document_id"),
    )
    op.create_index("ix_mail_facts_organization_id", "mail_facts", ["organization_id"])

    if op.get_bind().dialect.name == "postgresql":
        _postgres_extras()


def _postgres_extras() -> None:
    """Full-text index always; pgvector when the database allows it. Each step runs
    in a savepoint, so a refusal rolls back only that step."""
    bind = op.get_bind()
    with bind.begin_nested():
        op.execute(
            "CREATE INDEX ix_mail_chunks_tsv ON mail_chunks USING gin (to_tsvector('simple', text))"
        )
    try:
        with bind.begin_nested():
            op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    except sa.exc.DBAPIError as exc:
        logger.warning("pgvector is not available; mail search will use words only (%s)", exc)
        return
    with bind.begin_nested():
        op.execute(f"ALTER TABLE mail_chunks ADD COLUMN embedding vector({DIMENSIONS})")
        op.execute(
            "CREATE INDEX ix_mail_chunks_embedding ON mail_chunks "
            "USING hnsw (embedding vector_cosine_ops)"
        )


def downgrade() -> None:
    op.drop_index("ix_mail_facts_organization_id", table_name="mail_facts")
    op.drop_table("mail_facts")
    op.drop_table("mail_chunks")  # its indexes (and the vector column) go with it
    op.drop_index("ix_mail_messages_received", table_name="mail_messages")
    op.drop_table("mail_messages")
