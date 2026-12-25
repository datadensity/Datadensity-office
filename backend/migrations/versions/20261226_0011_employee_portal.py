"""employee_sessions and PIN reset links (D-049)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("employee_access") as batch:
        batch.add_column(sa.Column("pin_reset_token_hash", sa.String(64), nullable=True))
        batch.add_column(
            sa.Column("pin_reset_expires_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.create_unique_constraint(
            "uq_employee_access_pin_reset_token_hash", ["pin_reset_token_hash"]
        )

    op.create_table(
        "employee_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column(
            "access_id",
            sa.Uuid(),
            sa.ForeignKey("employee_access.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_agent", sa.String(512), nullable=True),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_employee_sessions_access_id", "employee_sessions", ["access_id"])


def downgrade() -> None:
    op.drop_index("ix_employee_sessions_access_id", table_name="employee_sessions")
    op.drop_table("employee_sessions")
    with op.batch_alter_table("employee_access") as batch:
        batch.drop_constraint("uq_employee_access_pin_reset_token_hash", type_="unique")
        batch.drop_column("pin_reset_expires_at")
        batch.drop_column("pin_reset_token_hash")
