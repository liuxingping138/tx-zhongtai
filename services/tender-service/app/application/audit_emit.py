"""招中标服务经 Outbox 上报的审计事件：只有任务调度页上的改计划、手动执行。机制在 platform_common.audit_emit。

导出、查看正文仍同步上报（app/core/audit.py），上报失败回 503，不放出没留痕的数据。
"""

from __future__ import annotations

from platform_common.audit_emit import AuditEmitter

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.domain.models import OutboxEvent

# 事件类型 -> (模块编码, 动作编码, 目标类型, 中文标签)
_EVENT_META = {
    "scheduler.updated": ("system.scheduler", "update", "scheduled_job", "修改每日同步计划"),
    "scheduler.triggered": ("system.scheduler", "execute", "scheduled_job", "手动执行定时任务"),
}

_emitter = AuditEmitter(
    service_name="tender-service",
    event_meta=_EVENT_META,
    outbox_model=OutboxEvent,
    session_factory=SessionLocal,
    get_settings=get_settings,
)

enqueue_event = _emitter.enqueue_event
outbox_loop = _emitter.outbox_loop
close_emitter = _emitter.aclose
