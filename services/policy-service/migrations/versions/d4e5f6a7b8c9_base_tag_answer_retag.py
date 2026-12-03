"""政策基础标签记下「重新解读」「重新补市场机会」的请求时间

之后的解读、市场机会批次不沿用这个时间之前开始的失败批次答好的行：模板没改时，那些旧答案会被原样抄回来，
人点名要的重问并没有发生。

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "policy_base_tags",
        sa.Column(
            "answer_retag_at", sa.DateTime(timezone=True), nullable=True, comment="重新解读或补市场机会的请求时间"
        ),
    )


def downgrade() -> None:
    op.drop_column("policy_base_tags", "answer_retag_at")
