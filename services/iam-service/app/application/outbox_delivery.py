"""Outbox 投递与运维：认领待投递事件发往审计服务，按租约回写结果；指标与受控重放。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx
from platform_common.audit_emit import PERMANENT_REJECTIONS
from platform_common.clock import utcnow
from platform_common.logging_setup import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.event_map import map_outbox_to_ingest
from app.application.outbox_policy import next_retry_delay, next_status
from app.core.config import Settings
from app.core.database import SessionLocal
from app.domain.models import OutboxEvent
from app.repositories import outbox as outbox_repo

logger = get_logger("iam.worker")
# 已投递的出站记录保留多久、一批删多少：和其他服务的公共 Outbox 一致。
OUTBOX_RETENTION = timedelta(days=30)
PURGE_BATCH = 5000


class DeliveryCounters:
    delivered = 0
    duplicate = 0
    retried = 0
    parked = 0
    lease_lost = 0


async def purge_delivered(*, now: datetime | None = None) -> int:
    """已投递的出站记录保留 OUTBOX_RETENTION（和其他服务一致），分批删、每批一个事务。"""

    before = (now or utcnow()) - OUTBOX_RETENTION
    total = 0
    while True:
        async with SessionLocal() as session:
            deleted = await outbox_repo.purge_delivered(session, before=before, limit=PURGE_BATCH)
            await session.commit()
        total += deleted
        if deleted < PURGE_BATCH:
            return total


async def claim_and_deliver(settings: Settings, client: httpx.AsyncClient) -> int:
    async with SessionLocal() as session:
        events = await outbox_repo.claim_batch(
            session,
            limit=settings.worker_batch_size,
            lease=timedelta(seconds=settings.worker_lease_seconds),
        )
        await session.commit()
    margin = timedelta(seconds=settings.worker_request_timeout_seconds + 1)
    for index, event in enumerate(events):
        # 一批是串行发的：前面几条都卡到超时，后面的租约可能已经到期、随时会被重新认领。剩下的这批不再发，
        # 等租约到期由下一轮重新认领（认领时多记的那次尝试不回退），免得拿着过期租约投递、和别人重复发。
        if event.lease_until is not None and event.lease_until - utcnow() < margin:
            logger.warning("outbox_batch_lease_short", remaining=len(events) - index)
            break
        await _deliver_one(settings, client, event)
    return len(events)


async def _deliver_one(settings: Settings, client: httpx.AsyncClient, event: OutboxEvent) -> None:
    expected_lease = event.lease_until
    if expected_lease is None:
        logger.warning("outbox_missing_lease", event_id=str(event.event_id))
        return
    try:
        body = map_outbox_to_ingest(event)
        json.dumps(body)
    except Exception as exc:
        # 事件本身转不成审计请求：重试也不会变，直接停放，不能让它卡在 delivering、每次租约到期又被认领
        logger.exception("outbox_map_failed", event_id=str(event.event_id))
        await _mark_failure(
            settings,
            event.event_id,
            expected_lease,
            settings.worker_max_attempts,
            f"map:{exc.__class__.__name__}",
        )
        return
    try:
        response = await client.post(
            "/internal/v1/audit/events",
            json=body,
            headers={
                "X-Internal-Service": "iam-service",
                "X-Internal-Token": settings.audit_ingest_secret,
            },
        )
    except httpx.HTTPError as exc:
        await _mark_failure(
            settings,
            event.event_id,
            expected_lease,
            event.attempts,
            f"network:{exc.__class__.__name__}",
        )
        return
    except Exception as exc:
        # 意料之外的错误也要回写：不回写的话这条一直停在 delivering，attempts 照加、却永远不会被停放
        logger.exception("outbox_deliver_unexpected", event_id=str(event.event_id))
        await _mark_failure(settings, event.event_id, expected_lease, event.attempts, f"error:{exc.__class__.__name__}")
        return

    if response.is_success:
        data = _json_data(response)
        async with SessionLocal() as session:
            ok = await outbox_repo.mark_delivered(session, event.event_id, expected_lease)
            await session.commit()
        if ok:
            DeliveryCounters.delivered += 1
            if data.get("duplicate"):
                DeliveryCounters.duplicate += 1
        else:
            DeliveryCounters.lease_lost += 1
            logger.warning("outbox_lease_lost", event_id=str(event.event_id), phase="delivered")
        return

    # 只有内容本身不合格（400/413/422）重试也不会变，直接停放。401/403 多半是两边换密钥、容器重建有先后，
    # 几分钟后就好：当它们也直接停放，轮换一次密钥就丢一批登录、改权限的审计。
    if response.status_code in PERMANENT_REJECTIONS:
        await _mark_failure(
            settings,
            event.event_id,
            expected_lease,
            settings.worker_max_attempts,
            f"http:{response.status_code}",
        )
        return
    await _mark_failure(settings, event.event_id, expected_lease, event.attempts, f"http:{response.status_code}")


def _json_data(response: httpx.Response) -> dict[str, Any]:
    try:
        raw = response.json()
    except ValueError:
        return {}
    payload = raw.get("data") if isinstance(raw, dict) else None
    return payload if isinstance(payload, dict) else {}


async def _mark_failure(
    settings: Settings,
    event_id: Any,
    expected_lease: Any,
    attempts: int,
    error_message: str,
) -> None:
    status = next_status(attempts=attempts, max_attempts=settings.worker_max_attempts)
    retry_at = None
    if status != "dead":
        retry_at = utcnow() + next_retry_delay(
            attempts=attempts,
            base_seconds=settings.worker_backoff_base_seconds,
            cap_seconds=settings.worker_backoff_cap_seconds,
        )
    async with SessionLocal() as session:
        ok = await outbox_repo.mark_retry(
            session,
            event_id,
            expected_lease,
            status=status,
            next_retry_at=retry_at,
            error_message=error_message,
        )
        await session.commit()
    if not ok:
        DeliveryCounters.lease_lost += 1
        logger.warning("outbox_lease_lost", event_id=str(event_id), phase="retry")
        return
    if status == "dead":
        DeliveryCounters.parked += 1
        logger.error("outbox_parked", event_id=str(event_id), error=error_message, attempts=attempts)
    else:
        DeliveryCounters.retried += 1
        logger.warning("outbox_retry", event_id=str(event_id), error=error_message, attempts=attempts)


async def metrics(session: AsyncSession) -> dict[str, Any]:
    """各状态事件数与最老未完成事件的等待时长，供 worker 日志和内部指标接口使用。"""
    return await outbox_repo.metrics(session)


async def replay(
    session: AsyncSession,
    *,
    event_id: uuid.UUID | None,
    event_type: str | None,
    statuses: tuple[str, ...],
    limit: int,
) -> int:
    """把指定状态的事件重置为 pending 重新投递，返回重置条数；调用方负责提交事务。"""
    return await outbox_repo.replay(session, event_id=event_id, event_type=event_type, statuses=statuses, limit=limit)
