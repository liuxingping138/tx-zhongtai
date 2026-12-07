"""tender-worker：持本服务的调度锁，每晚把统计表算好。只读源库，只写 tender_db。"""

from __future__ import annotations

from platform_common.scheduler import SchedulerRunner

from app.application.scheduled_jobs import scheduler
from app.core.database import SessionLocal, engine

# 与 IAM、审计、政策、AI 的锁键不同：各服务各自一个 leader，库也各自独立。
LEADER_LOCK = 72120261207

runner = SchedulerRunner(
    scheduler, engine=engine, session_factory=SessionLocal, leader_lock=LEADER_LOCK, logger_name="tender.scheduler"
)
