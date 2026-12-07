"""招中标服务登记的定时任务：每晚同步统计表。调度引擎在 platform_common.scheduler，执行在 tender-worker 里。"""

from __future__ import annotations

from platform_common.scheduler import Job, Scheduler

from app.application import stat_sync
from app.application.audit_emit import enqueue_event
from app.domain.models import ScheduledJob, ScheduledRun, SchedulerHeartbeat

TENDER_STATS = "tender_stats"
# 首次回填要把全部历史采集日逐天算一遍（两张表各一两千天），给足时间；中断了已算的保留，下次接着补。
TIMEOUT_SECONDS = 6 * 3600

scheduler = Scheduler(
    jobs=[
        Job(
            TENDER_STATS,
            "招中标统计同步",
            stat_sync.run,
            timeout_seconds=TIMEOUT_SECONDS,
            public_errors=stat_sync.PUBLIC_ERRORS,
        )
    ],
    job_model=ScheduledJob,
    run_model=ScheduledRun,
    heartbeat_model=SchedulerHeartbeat,
    audit=enqueue_event,
)
