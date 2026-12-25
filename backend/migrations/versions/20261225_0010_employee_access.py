"""employee_access, organizations.employee_prefix and hr_profile (D-048)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch:
        batch.add_column(sa.Column("employee_prefix", sa.String(3), nullable=True))
        batch.create_unique_constraint("uq_organizations_employee_prefix", ["employee_prefix"])
        batch.add_column(sa.Column("hr_profile", sa.Text(), nullable=True))

    op.create_table(
        "employee_access",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("employee_code", sa.String(16), nullable=False),
        sa.Column("invite_token_hash", sa.String(64), nullable=True),
        sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invite_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pin_hash", sa.String(128), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "employee_id"),
        sa.UniqueConstraint("employee_code"),
        sa.UniqueConstraint("invite_token_hash"),
    )
    op.create_index("ix_employee_access_organization_id", "employee_access", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_employee_access_organization_id", table_name="employee_access")
    op.drop_table("employee_access")
    with op.batch_alter_table("organizations") as batch:
        batch.drop_column("hr_profile")
        batch.drop_constraint("uq_organizations_employee_prefix", type_="unique")
        batch.drop_column("employee_prefix")
