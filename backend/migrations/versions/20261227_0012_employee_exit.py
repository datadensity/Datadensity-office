"""employee_access.access_ends_at: portal access after an exit (D-050)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("employee_access") as batch:
        batch.add_column(sa.Column("access_ends_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("employee_access") as batch:
        batch.drop_column("access_ends_at")
