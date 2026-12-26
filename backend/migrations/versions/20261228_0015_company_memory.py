"""company memory: chats and documents next to email, and imports of the past (D-058)

Only adds columns (with defaults, so existing rows stay valid) and one table.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mail_messages",
        sa.Column("source", sa.String(16), nullable=False, server_default="email"),
    )
    op.add_column(
        "mail_messages", sa.Column("place", sa.String(255), nullable=False, server_default="")
    )
    op.add_column(
        "mail_messages", sa.Column("link", sa.String(500), nullable=False, server_default="")
    )
    op.add_column(
        "mail_facts",
        sa.Column("estimated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "memory_imports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("account", sa.String(320), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("cursor", sa.Text(), nullable=False),
        sa.Column("imported", sa.Integer(), nullable=False),
        sa.Column("reached", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "source"),
    )


def downgrade() -> None:
    op.drop_table("memory_imports")
    op.drop_column("mail_facts", "estimated")
    op.drop_column("mail_messages", "link")
    op.drop_column("mail_messages", "place")
    op.drop_column("mail_messages", "source")
