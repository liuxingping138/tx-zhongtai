"""部门负责人：部门加负责人（先留空，以后在部门管理页编辑）

Revision ID: d3f8a1c5b207
Revises: c6d1e8f2a904
Create Date: 2026-12-01
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d3f8a1c5b207"
down_revision: Union[str, None] = "c6d1e8f2a904"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "iam_departments",
        sa.Column("leader_id", postgresql.UUID(as_uuid=True), nullable=True, comment="负责人ID"),
    )
    op.create_foreign_key(
        "iam_departments_leader_id_fkey",
        "iam_departments",
        "iam_users",
        ["leader_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_iam_departments_leader_id", "iam_departments", ["leader_id"])


def downgrade() -> None:
    op.drop_index("ix_iam_departments_leader_id", table_name="iam_departments")
    op.drop_constraint("iam_departments_leader_id_fkey", "iam_departments", type_="foreignkey")
    op.drop_column("iam_departments", "leader_id")
