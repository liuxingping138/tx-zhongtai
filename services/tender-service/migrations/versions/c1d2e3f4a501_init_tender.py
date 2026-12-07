"""招中标库：每日统计、调度三张表、出站审计；登记每天 23:00 的统计同步

原来招中标统计每次现查两千万行的原始表，第一次进页面要等几十秒。改成 tender-worker 每晚把按采集日、省份的聚合
算好存进这里，页面前天及更早直接读表。源表仍只读。表结构冻结成字面量，不 import 运行时模型。

Revision ID: c1d2e3f4a501
Revises:
Create Date: 2026-12-07
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c1d2e3f4a501"
down_revision: Union[str, None] = None
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None

JOB = "tender_stats"
# 用户定的：原始表每天回写人工处理的状态，同步排在晚上 23:00，任务调度页可改。
DAILY_TIME = "23:00"


def upgrade() -> None:
    op.create_table(
        "tender_stat_daily",
        sa.Column("kind", sa.String(16), primary_key=True, comment="数据类型（purchaser 招标、winbid 中标）"),
        sa.Column("collect_date", sa.Date(), primary_key=True, comment="采集日期"),
        sa.Column("province", sa.Text(), primary_key=True, comment="招标单位省份（源表原值，空值记为空串）"),
        sa.Column("total", sa.Integer(), nullable=False, comment="采集入库数"),
        sa.Column("processed", sa.Integer(), nullable=False, comment="人工已处理数（状态为 1）"),
        comment="招中标每日统计（按采集日、省份）",
    )
    op.create_table(
        "tender_stat_days",
        sa.Column("kind", sa.String(16), primary_key=True, comment="数据类型（purchaser 招标、winbid 中标）"),
        sa.Column("collect_date", sa.Date(), primary_key=True, comment="采集日期"),
        sa.Column("total", sa.Integer(), nullable=False, comment="当天采集入库数"),
        sa.Column("processed", sa.Integer(), nullable=False, comment="当天人工已处理数"),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False, comment="最近统计时间"),
        comment="招中标每日统计的同步记录",
    )
    op.create_index("ix_tender_stat_days_synced_at", "tender_stat_days", ["synced_at"])

    op.create_table(
        "tender_scheduled_jobs",
        sa.Column("code", sa.String(40), primary_key=True, comment="任务编码"),
        sa.Column("enabled", sa.Boolean(), nullable=False, comment="是否启用每日计划"),
        sa.Column("daily_time", sa.String(5), nullable=False, comment="北京时间每日执行时刻"),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False, comment="下次计划时间"),
        sa.Column("version", sa.Integer(), nullable=False, comment="配置版本"),
        comment="定时任务配置",
    )
    op.create_table(
        "tender_scheduled_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, comment="执行编号"),
        sa.Column(
            "job_code", sa.String(40), sa.ForeignKey("tender_scheduled_jobs.code"), nullable=False, comment="任务编码"
        ),
        sa.Column("trigger", sa.String(16), nullable=False, comment="触发方式"),
        sa.Column("actor_name", sa.String(255), nullable=False, comment="发起人"),
        sa.Column("status", sa.String(16), nullable=False, comment="执行状态"),
        sa.Column("attempts", sa.Integer(), nullable=False, comment="已尝试次数"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, comment="入队时间"),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False, comment="原计划时间"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, comment="可执行或重试时间"),
        sa.Column("started_at", sa.DateTime(timezone=True), comment="首次开始时间"),
        sa.Column("finished_at", sa.DateTime(timezone=True), comment="结束时间"),
        sa.Column("sync_run_id", postgresql.UUID(as_uuid=True), comment="当前同步批次编号"),
        sa.Column("error_message", sa.Text(), comment="最近一次失败原因"),
        sa.Column("result", postgresql.JSONB(), comment="同步结果摘要"),
        comment="定时任务执行记录",
    )
    op.create_index(
        "uq_scheduled_run_active",
        "tender_scheduled_runs",
        ["job_code"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running', 'retrying')"),
    )
    op.create_index("ix_scheduled_run_history", "tender_scheduled_runs", ["job_code", "created_at"])
    op.create_table(
        "tender_scheduler_heartbeat",
        sa.Column("id", sa.Integer(), primary_key=True, comment="固定记录编号"),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False, comment="最近心跳时间"),
        comment="调度进程心跳",
    )

    op.create_table(
        "tender_outbox",
        sa.Column("event_id", postgresql.UUID(as_uuid=True), primary_key=True, comment="事件ID"),
        sa.Column("event_type", sa.String(128), nullable=False, comment="事件类型"),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1", comment="事件结构版本"),
        sa.Column("payload", postgresql.JSONB(), nullable=False, comment="事件内容"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", comment="投递状态"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0", comment="重试次数"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True, comment="下次重试时间"),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True, comment="租约截止时间"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, comment="创建时间"),
        sa.Column("error_message", sa.Text(), nullable=True, comment="失败原因"),
        comment="招中标服务出站事件",
    )
    op.create_index("ix_tender_outbox_status", "tender_outbox", ["status"])
    op.create_index("ix_tender_outbox_next_retry_at", "tender_outbox", ["next_retry_at"])

    # 首次上线排在下一个 23:00（第一次执行会把历史回填完）；以后重启沿用持久化的到期时间。
    op.execute(f"""
        INSERT INTO tender_scheduled_jobs(code, enabled, daily_time, next_run_at, version)
        SELECT '{JOB}', true, '{DAILY_TIME}',
               CASE WHEN (now() AT TIME ZONE 'Asia/Shanghai')::time < time '{DAILY_TIME}'
                    THEN (now() AT TIME ZONE 'Asia/Shanghai')::date + time '{DAILY_TIME}'
                    ELSE (now() AT TIME ZONE 'Asia/Shanghai')::date + time '{DAILY_TIME}' + interval '1 day'
               END AT TIME ZONE 'Asia/Shanghai',
               1
    """)


def downgrade() -> None:
    op.drop_index("ix_tender_outbox_next_retry_at", table_name="tender_outbox")
    op.drop_index("ix_tender_outbox_status", table_name="tender_outbox")
    op.drop_table("tender_outbox")
    op.drop_table("tender_scheduler_heartbeat")
    op.drop_table("tender_scheduled_runs")
    op.drop_table("tender_scheduled_jobs")
    op.drop_index("ix_tender_stat_days_synced_at", table_name="tender_stat_days")
    op.drop_table("tender_stat_days")
    op.drop_table("tender_stat_daily")
