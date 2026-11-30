"""页面访问与停留仓储查询，以及平台概览所需的业务操作查询。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import AuditEvent, UserPageVisit
from app.domain.overview import NON_BUSINESS_ACTIONS, VisitRecordInput


async def upsert_page_visit(session: AsyncSession, record: VisitRecordInput) -> UserPageVisit:
    """按 visit_key 幂等记录或更新一次页面访问：同一访次心跳原地刷新停留秒数和最近活跃时间。"""

    existing = (
        await session.execute(select(UserPageVisit).where(UserPageVisit.visit_key == record.visit_key))
    ).scalar_one_or_none()
    if existing is not None:
        if existing.user_id != record.user_id:
            return existing
        existing.duration_seconds = max(existing.duration_seconds, record.duration_seconds)
        existing.last_active_at = max(existing.last_active_at, record.now_utc)
        existing.page_path = record.page_path
        existing.page_title = record.page_title
        existing.module_key = record.module_key
        if record.display_name:
            existing.display_name = record.display_name
        await session.flush()
        return existing

    row = UserPageVisit(
        visit_key=record.visit_key,
        user_id=record.user_id,
        username=record.username,
        display_name=record.display_name or record.username,
        session_id=record.session_id,
        module_key=record.module_key,
        page_path=record.page_path,
        page_title=record.page_title,
        entered_at=record.now_utc,
        last_active_at=record.now_utc,
        duration_seconds=record.duration_seconds,
    )
    session.add(row)
    try:
        await session.flush()
        return row
    except IntegrityError:
        await session.rollback()
        again = (
            await session.execute(select(UserPageVisit).where(UserPageVisit.visit_key == record.visit_key))
        ).scalar_one()
        if again.user_id == record.user_id:
            again.duration_seconds = max(again.duration_seconds, record.duration_seconds)
            again.last_active_at = max(again.last_active_at, record.now_utc)
            await session.flush()
        return again


async def list_visits_in_range(
    session: AsyncSession,
    *,
    start_utc: datetime,
    end_utc: datetime,
    module_key: str | None = None,
    user_id: str | None = None,
) -> list[UserPageVisit]:
    stmt = select(UserPageVisit).where(
        UserPageVisit.entered_at >= start_utc,
        UserPageVisit.entered_at < end_utc,
    )
    if module_key and module_key != "all":
        stmt = stmt.where(UserPageVisit.module_key == module_key)
    if user_id:
        stmt = stmt.where(UserPageVisit.user_id == user_id)
    stmt = stmt.order_by(UserPageVisit.entered_at.desc())
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_recent_online_visits(
    session: AsyncSession,
    *,
    since_utc: datetime,
    module_key: str | None = None,
) -> list[UserPageVisit]:
    stmt = select(UserPageVisit).where(UserPageVisit.last_active_at >= since_utc)
    if module_key and module_key != "all":
        stmt = stmt.where(UserPageVisit.module_key == module_key)
    stmt = stmt.order_by(UserPageVisit.last_active_at.desc())
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_latest_visit_time_by_user(session: AsyncSession) -> dict[str, datetime]:
    stmt = select(UserPageVisit.user_id, func.max(UserPageVisit.last_active_at)).group_by(UserPageVisit.user_id)
    rows = (await session.execute(stmt)).all()
    return {str(uid): ts for uid, ts in rows if uid and ts is not None}


async def list_business_events_in_range(
    session: AsyncSession,
    *,
    start_utc: datetime,
    end_utc: datetime,
    user_id: str | None = None,
) -> list[AuditEvent]:
    stmt = select(AuditEvent).where(
        AuditEvent.occurred_at >= start_utc,
        AuditEvent.occurred_at < end_utc,
        AuditEvent.outcome == "success",
        AuditEvent.actor_id.is_not(None),
        AuditEvent.action_code.notin_(tuple(NON_BUSINESS_ACTIONS)),
    )
    if user_id:
        stmt = stmt.where(AuditEvent.actor_id == user_id)
    stmt = stmt.order_by(AuditEvent.occurred_at.desc())
    result = await session.execute(stmt)
    return list(result.scalars().all())
