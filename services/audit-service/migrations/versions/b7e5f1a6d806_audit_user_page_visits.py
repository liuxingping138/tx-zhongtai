"""新增页面访问与停留记录表 audit_user_page_visits，支撑平台概览 PV/UV/有效在线时长与足迹统计。

Revision ID: b7e5f1a6d806
Revises: a6d4e0f5c705
Create Date: 2026-11-30
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7e5f1a6d806"
down_revision: Union[str, None] = "a6d4e0f5c705"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_user_page_visits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, comment="主键"),
        sa.Column("visit_key", sa.String(64), nullable=False, unique=True, comment="单次访问标识"),
        sa.Column("user_id", sa.String(64), nullable=False, comment="用户ID"),
        sa.Column("username", sa.String(64), nullable=False, server_default="", comment="用户名"),
        sa.Column("display_name", sa.String(128), nullable=False, server_default="", comment="姓名"),
        sa.Column("session_id", sa.String(64), nullable=False, server_default="", comment="会话ID"),
        sa.Column("module_key", sa.String(32), nullable=False, comment="一级模块编码"),
        sa.Column("page_path", sa.String(255), nullable=False, comment="规范化页面路径"),
        sa.Column("page_title", sa.String(128), nullable=False, comment="页面名称"),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False, comment="进入时间"),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False, comment="最近活跃时间"),
        sa.Column("duration_seconds", sa.Integer(), nullable=False, server_default="0", comment="前台有效停留秒数"),
        comment="页面访问与停留记录",
    )
    op.create_index("ix_audit_page_visits_entered_at", "audit_user_page_visits", ["entered_at"])
    op.create_index("ix_audit_page_visits_last_active_at", "audit_user_page_visits", ["last_active_at"])
    op.create_index("ix_audit_page_visits_user_entered", "audit_user_page_visits", ["user_id", "entered_at"])
    op.create_index("ix_audit_page_visits_module_entered", "audit_user_page_visits", ["module_key", "entered_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_page_visits_module_entered", table_name="audit_user_page_visits")
    op.drop_index("ix_audit_page_visits_user_entered", table_name="audit_user_page_visits")
    op.drop_index("ix_audit_page_visits_last_active_at", table_name="audit_user_page_visits")
    op.drop_index("ix_audit_page_visits_entered_at", table_name="audit_user_page_visits")
    op.drop_table("audit_user_page_visits")
