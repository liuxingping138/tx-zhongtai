"""部门：公司组织架构的部门树，用户挂到部门下；预置公司现有的 10 个部门

Revision ID: c6d1e8f2a904
Revises: b4c8d2e6f013
Create Date: 2026-12-01
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c6d1e8f2a904"
down_revision: Union[str, None] = "b4c8d2e6f013"
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

# 用户给的部门清单（2026-12-01），平铺为顶层部门，顺序即排序。之后在「部门管理」页维护。
INITIAL_DEPARTMENTS: tuple[str, ...] = (
    "行业研究部",
    "市场部",
    "对标数据部",
    "数据分析部",
    "人事行政部",
    "财务部",
    "研发部",
    "项目部",
    "研究部",
    "产品部",
)


# 用户给的现有人员归属（2026-12-01）：按显示名对上唯一一个未删除账号才放进去，
# 对不上（没这个人、同名多个）的不猜，留给管理员在用户管理里选；已有部门的不动。
INITIAL_ASSIGNMENTS: tuple[tuple[str, str], ...] = (
    ("贺云", "行业研究部"),
    ("王传珍", "研究部"),
    ("赵佳莹", "研究部"),
    ("马丽", "数据分析部"),
    ("刘晓婉", "产品部"),
    ("郑志远", "产品部"),
    ("张晓宇", "产品部"),
)

ASSIGN_SQL = sa.text(
    """
    UPDATE iam_users AS u
       SET department_id = d.id
      FROM iam_departments AS d
     WHERE d.parent_id IS NULL
       AND d.name = :department
       AND u.display_name = :person
       AND u.status <> 'deleted'
       AND u.department_id IS NULL
       AND (
           SELECT count(*) FROM iam_users AS same
            WHERE same.display_name = :person AND same.status <> 'deleted'
       ) = 1
    """
)


def upgrade() -> None:
    departments = op.create_table(
        "iam_departments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, comment="主键"),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True, comment="上级部门ID"),
        sa.Column("name", sa.String(length=64), nullable=False, comment="部门名称"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0", comment="排序"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active", comment="状态"),
        sa.Column("version", sa.Integer(), nullable=False, comment="版本号"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, comment="创建时间"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, comment="更新时间"),
        sa.ForeignKeyConstraint(["parent_id"], ["iam_departments.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        comment="部门",
    )
    op.create_index("ix_iam_departments_parent_id", "iam_departments", ["parent_id"])
    op.create_index(
        "uq_iam_departments_top_name",
        "iam_departments",
        ["name"],
        unique=True,
        postgresql_where=sa.text("parent_id IS NULL"),
    )
    op.create_index(
        "uq_iam_departments_parent_name",
        "iam_departments",
        ["parent_id", "name"],
        unique=True,
        postgresql_where=sa.text("parent_id IS NOT NULL"),
    )
    op.add_column(
        "iam_users",
        sa.Column("department_id", postgresql.UUID(as_uuid=True), nullable=True, comment="所属部门ID"),
    )
    op.create_foreign_key(
        "iam_users_department_id_fkey",
        "iam_users",
        "iam_departments",
        ["department_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_iam_users_department_id", "iam_users", ["department_id"])

    now = datetime.now(UTC)
    op.bulk_insert(
        departments,
        [
            {
                "id": uuid.uuid4(),
                "parent_id": None,
                "name": name,
                "sort_order": (index + 1) * 10,
                "status": "active",
                "version": 1,
                "created_at": now,
                "updated_at": now,
            }
            for index, name in enumerate(INITIAL_DEPARTMENTS)
        ],
    )
    for person, department in INITIAL_ASSIGNMENTS:
        op.execute(ASSIGN_SQL.bindparams(person=person, department=department))


def downgrade() -> None:
    op.drop_index("ix_iam_users_department_id", table_name="iam_users")
    op.drop_constraint("iam_users_department_id_fkey", "iam_users", type_="foreignkey")
    op.drop_column("iam_users", "department_id")
    op.drop_index("uq_iam_departments_parent_name", table_name="iam_departments")
    op.drop_index("uq_iam_departments_top_name", table_name="iam_departments")
    op.drop_index("ix_iam_departments_parent_id", table_name="iam_departments")
    op.drop_table("iam_departments")
