"""页面访问记录补 (user_id, last_active_at) 索引：概览每次按人取「最近一次访问」，没有它要整表扫描。

Revision ID: c8f6a2b7e907
Revises: b7e5f1a6d806
Create Date: 2026-11-29
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "c8f6a2b7e907"
down_revision: Union[str, None] = "b7e5f1a6d806"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_audit_page_visits_user_last_active", "audit_user_page_visits", ["user_id", "last_active_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_audit_page_visits_user_last_active", table_name="audit_user_page_visits")
