"""校准资料库 is_defined 标记与 file_type 非空状态一致，修复历史快照脏数据导致的统计口径偏差

Revision ID: f6a7b8c9d006
Revises: e5f6a7b8c905
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "f6a7b8c9d006"
down_revision: str | None = "e5f6a7b8c905"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE thinktank_knowledge_files "
        "SET is_defined = (btrim(file_type) <> '') "
        "WHERE is_defined IS DISTINCT FROM (btrim(file_type) <> '')"
    )


def downgrade() -> None:
    # 存量脏数据校准为幂等修正，无需回滚
    pass
