"""导出和管理拆成独立能力：写操作所需档位从 FULL 改成 MANAGE

原来档位逐档包含（查看 < 导出 < 管理），勾了管理就必然能导出。改成能力位后 MANAGE = 查看 + 管理、
FULL = 查看 + 导出 + 管理，写操作只要求管理能力。授权表里已有的 FULL 不动：它仍含管理，没有人掉权。

Revision ID: b4c8d2e6f013
Revises: a1f2e3d4c506
Create Date: 2026-11-30
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "b4c8d2e6f013"
down_revision: Union[str, None] = "a1f2e3d4c506"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE iam_resource_actions SET required_level = 'MANAGE' WHERE required_level = 'FULL'")


def downgrade() -> None:
    # 旧代码不认识 MANAGE：动作改回 FULL；之后授出的 MANAGE 在旧代码里只能补成 FULL 才不掉写权限（会多出导出能力）。
    op.execute("UPDATE iam_resource_actions SET required_level = 'FULL' WHERE required_level = 'MANAGE'")
    op.execute("UPDATE iam_role_grants SET level = 'FULL' WHERE level = 'MANAGE'")
    op.execute("UPDATE iam_user_grants SET level = 'FULL' WHERE level = 'MANAGE'")
