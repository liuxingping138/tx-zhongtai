"""任务调度页上招中标的任务。路由由公共调度引擎生成，资源 system.scheduler 经 IAM 判权。"""

from __future__ import annotations

from platform_common.scheduler import build_scheduler_router

from app.api.security import require_tender_permission
from app.application.scheduled_jobs import scheduler
from app.core.database import get_db_session

router = build_scheduler_router(
    scheduler,
    prefix="/api/v1/tender/scheduled-jobs",
    require_permission=require_tender_permission,
    get_db_session=get_db_session,
)
