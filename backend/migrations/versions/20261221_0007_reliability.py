"""reliability: one active job per dedupe key, idle sessions, backups, integrity reports

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE = sa.text("status IN ('QUEUED', 'RUNNING')")


def upgrade() -> None:
    # Older duplicates (possible before this index) would block it: keep the
    # oldest active job per key and mark the rest as failed.
    op.execute(
        """
        UPDATE jobs SET status = 'FAILED', last_error = 'Duplicate of an active job.'
        WHERE dedupe_key IS NOT NULL AND status IN ('QUEUED', 'RUNNING')
          AND EXISTS (
            SELECT 1 FROM jobs AS older
            WHERE older.dedupe_key = jobs.dedupe_key
              AND older.status IN ('QUEUED', 'RUNNING')
              AND (older.created_at < jobs.created_at
                   OR (older.created_at = jobs.created_at AND older.id < jobs.id))
          )
        """
    )
    op.create_index(
        "uq_jobs_active_dedupe_key",
        "jobs",
        ["dedupe_key"],
        unique=True,
        sqlite_where=ACTIVE,
        postgresql_where=ACTIVE,
    )
    with op.batch_alter_table("user_sessions") as batch:
        batch.add_column(sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("organizations") as batch:
        batch.add_column(
            sa.Column("automatic_backups", sa.Boolean(), nullable=False, server_default=sa.true())
        )
    op.create_table(
        "spreadsheet_backups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_spreadsheet_backups_organization_id", "spreadsheet_backups", ["organization_id"]
    )
    op.create_table(
        "integrity_reports",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("issue_count", sa.Integer(), nullable=False),
        sa.Column("issues", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("organization_id"),
    )


def downgrade() -> None:
    op.drop_table("integrity_reports")
    op.drop_index("ix_spreadsheet_backups_organization_id", "spreadsheet_backups")
    op.drop_table("spreadsheet_backups")
    with op.batch_alter_table("organizations") as batch:
        batch.drop_column("automatic_backups")
    with op.batch_alter_table("user_sessions") as batch:
        batch.drop_column("last_seen_at")
    op.drop_index("uq_jobs_active_dedupe_key", "jobs")
