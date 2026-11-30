"""政策 AI 打标按北京日期记每日费用（policy_ai_daily_costs），每日上限按实际花钱那天算

原来按批次开始时间把整批费用记到开始那天，跨零点的批次让单日能花到上限的两倍左右。
历史数据按批次开始日期回填：已结束的批次用各任务的步骤费用列，还在跑的批次用已轮询到的累计费用（cost）。

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 冻结在这一步：任务编码 -> 批次上的费用列（与 app.aitag.domain.tasks.TASK_COST 当时一致）。
TASK_COST = {
    "type": "type_cost",
    "interpret": "interpret_cost",
    "opportunity": "opportunity_cost",
    "scenario": "scenario_cost",
    "enrich": "enrich_cost",
}


def upgrade() -> None:
    op.create_table(
        "policy_ai_daily_costs",
        sa.Column("task", sa.String(16), primary_key=True, comment="任务编码"),
        sa.Column("day", sa.Date(), primary_key=True, comment="日期（北京时间）"),
        sa.Column("cost", sa.Numeric(14, 6), nullable=False, server_default="0", comment="费用(元)"),
        comment="政策AI打标每日费用",
    )
    day = "(started_at AT TIME ZONE 'Asia/Shanghai')::date"
    parts = [
        f"SELECT '{code}' AS task, {day} AS day, {column} AS cost FROM policy_ai_runs "
        f"WHERE status <> 'running' AND {column} > 0"
        for code, column in TASK_COST.items()
    ]
    parts.append(f"SELECT task, {day} AS day, cost FROM policy_ai_runs WHERE status = 'running' AND cost > 0")
    op.execute(
        "INSERT INTO policy_ai_daily_costs (task, day, cost) "
        f"SELECT task, day, sum(cost) FROM ({' UNION ALL '.join(parts)}) AS spent GROUP BY task, day"
    )


def downgrade() -> None:
    op.drop_table("policy_ai_daily_costs")
