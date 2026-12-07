"""本服务库 tender_db 的表：每日统计、调度三张表、出站审计。源表不在这里，永远只读。"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from platform_common.orm_base import Base
from platform_common.scheduler.models import (
    ScheduledJobMixin,
    ScheduledRunMixin,
    SchedulerHeartbeatMixin,
    run_table_args,
)
from sqlalchemy import Date, DateTime, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column


class StatDaily(Base):
    """一个采集日、一个省份一行：页面的每日趋势和省份分布都从这里加总。"""

    __tablename__ = "tender_stat_daily"
    __table_args__ = {"comment": "招中标每日统计（按采集日、省份）"}

    kind: Mapped[str] = mapped_column(String(16), primary_key=True, comment="数据类型（purchaser 招标、winbid 中标）")
    collect_date: Mapped[date] = mapped_column(Date, primary_key=True, comment="采集日期")
    province: Mapped[str] = mapped_column(Text, primary_key=True, comment="招标单位省份（源表原值，空值记为空串）")
    total: Mapped[int] = mapped_column(Integer, nullable=False, comment="采集入库数")
    processed: Mapped[int] = mapped_column(Integer, nullable=False, comment="人工已处理数（状态为 1）")


class StatDay(Base):
    """哪天已经统计过、什么时候统计的。当天源表一条都没有也有一行，页面据此区分「0 条」和「还没统计」。"""

    __tablename__ = "tender_stat_days"
    __table_args__ = (
        Index("ix_tender_stat_days_synced_at", "synced_at"),
        {"comment": "招中标每日统计的同步记录"},
    )

    kind: Mapped[str] = mapped_column(String(16), primary_key=True, comment="数据类型（purchaser 招标、winbid 中标）")
    collect_date: Mapped[date] = mapped_column(Date, primary_key=True, comment="采集日期")
    total: Mapped[int] = mapped_column(Integer, nullable=False, comment="当天采集入库数")
    processed: Mapped[int] = mapped_column(Integer, nullable=False, comment="当天人工已处理数")
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="最近统计时间")


class ScheduledJob(ScheduledJobMixin, Base):
    __tablename__ = "tender_scheduled_jobs"
    __table_args__ = {"comment": "定时任务配置"}


class ScheduledRun(ScheduledRunMixin, Base):
    __tablename__ = "tender_scheduled_runs"
    __jobs_table__ = "tender_scheduled_jobs"
    __table_args__ = run_table_args("定时任务执行记录")


class SchedulerHeartbeat(SchedulerHeartbeatMixin, Base):
    __tablename__ = "tender_scheduler_heartbeat"
    __table_args__ = {"comment": "调度进程心跳"}


class OutboxEvent(Base):
    __tablename__ = "tender_outbox"
    __table_args__ = {"comment": "招中标服务出站事件"}

    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, comment="事件ID"
    )
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, comment="事件类型")
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="事件结构版本")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, comment="事件内容")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True, comment="投递状态")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="重试次数")
    next_retry_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True, comment="下次重试时间"
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, comment="租约截止时间")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="创建时间")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="失败原因")
