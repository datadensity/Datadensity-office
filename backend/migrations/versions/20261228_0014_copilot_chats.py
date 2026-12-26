"""copilot_chats, copilot_chat_messages: saved copilot conversations (D-057)

Only adds tables.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "copilot_chats",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_copilot_chats_owner", "copilot_chats", ["organization_id", "user_id", "updated_at"]
    )
    op.create_table(
        "copilot_chat_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "chat_id",
            sa.Uuid(),
            sa.ForeignKey("copilot_chats.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("saved", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_copilot_chat_messages_chat", "copilot_chat_messages", ["chat_id", "position"]
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_chat_messages_chat", table_name="copilot_chat_messages")
    op.drop_table("copilot_chat_messages")
    op.drop_index("ix_copilot_chats_owner", table_name="copilot_chats")
    op.drop_table("copilot_chats")
