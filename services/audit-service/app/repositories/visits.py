"""页面访问与停留仓储查询，以及平台概览所需的业务操作查询。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.domain.models import AuditEvent, UserPageVisit
from app.domain.overview import NON_BUSINESS_ACTIONS, VisitRecordInput

# 停留秒数是前端报的，服务端按真实流逝时间封顶：同一访次两次上报之间最多涨「隔了多少秒 + 余量」，
# 新访次第一次上报最多这么多秒（前端进页面先报 0，之后每分钟一次；首报失败时下一次也在这个范围内）。
DURATION_SLACK_SECONDS = 5
FIRST_REPORT_MAX_SECONDS = 120


def capped_duration(existing: UserPageVisit, reported: int, now_utc: datetime) -> int:
    last = existing.last_active_at
    elapsed = max(0, int((now_utc - last).total_seconds())) if last is not None else 0
    ceiling = existing.duration_seconds + elapsed + DURATION_SLACK_SECONDS
    return max(existing.duration_seconds, min(reported, ceiling))


async def upsert_page_visit(session: AsyncSession, record: VisitRecordInput) -> UserPageVisit | None:
    """按 visit_key 幂等记录或更新一次页面访问：同一访次心跳原地刷新停留秒数和最近活跃时间。

    visit_key 已被别人占用时返回 None，不动、也不透出对方的记录。
    """

    existing = (
        await session.execute(select(UserPageVisit).where(UserPageVisit.visit_key == record.visit_key))
    ).scalar_one_or_none()
    if existing is not None:
        if existing.user_id != record.user_id:
            return None
        existing.duration_seconds = capped_duration(existing, record.duration_seconds, record.now_utc)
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
        duration_seconds=min(record.duration_seconds, FIRST_REPORT_MAX_SECONDS),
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
        if again.user_id != record.user_id:
            return None
        again.duration_seconds = capped_duration(again, record.duration_seconds, record.now_utc)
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


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _module_condition(module_key: str) -> ColumnElement[bool]:
    """模块编码第一段等于 module_key（与 normalize_module_key 的口径一致），下推到 SQL，不在内存里筛。"""

    return or_(
        AuditEvent.module_code == module_key,
        AuditEvent.module_code.like(f"{_escape_like(module_key)}.%", escape="\\"),
    )


def _business_event_conditions(
    start_utc: datetime, end_utc: datetime, *, module_key: str | None, user_id: str | None
) -> list[ColumnElement[bool]]:
    conds: list[ColumnElement[bool]] = [
        AuditEvent.occurred_at >= start_utc,
        AuditEvent.occurred_at < end_utc,
        AuditEvent.outcome == "success",
        AuditEvent.actor_id.is_not(None),
        AuditEvent.action_code.notin_(tuple(NON_BUSINESS_ACTIONS)),
    ]
    if module_key and module_key != "all":
        conds.append(_module_condition(module_key))
    if user_id:
        conds.append(AuditEvent.actor_id == user_id)
    return conds


async def list_business_events_in_range(
    session: AsyncSession,
    *,
    start_utc: datetime,
    end_utc: datetime,
    user_id: str | None = None,
    module_key: str | None = None,
) -> list[AuditEvent]:
    """概览要逐条用的业务事件。只取用到的几列：changes 之类的大字段不读进内存。"""

    stmt = (
        select(AuditEvent)
        .options(
            load_only(
                AuditEvent.event_id,
                AuditEvent.actor_id,
                AuditEvent.module_code,
                AuditEvent.action_code,
                AuditEvent.summary,
                AuditEvent.occurred_at,
            )
        )
        .where(*_business_event_conditions(start_utc, end_utc, module_key=module_key, user_id=user_id))
        .order_by(AuditEvent.occurred_at.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


@dataclass(frozen=True)
class PeriodTotals:
    """环比用的上一期总量：只要人数、次数、时长，在库里按人汇总，不把上一期的明细整段读出来。"""

    visit_count_by_user: dict[str, int]
    duration_by_user: dict[str, int]
    event_count_by_user: dict[str, int]

    def restricted(self, allowed_user_ids: set[str]) -> PeriodTotals:
        return PeriodTotals(
            {k: v for k, v in self.visit_count_by_user.items() if k in allowed_user_ids},
            {k: v for k, v in self.duration_by_user.items() if k in allowed_user_ids},
            {k: v for k, v in self.event_count_by_user.items() if k in allowed_user_ids},
        )

    @property
    def users(self) -> set[str]:
        return set(self.visit_count_by_user) | set(self.event_count_by_user)

    @property
    def pv(self) -> int:
        return sum(self.visit_count_by_user.values())

    @property
    def duration_seconds(self) -> int:
        return sum(self.duration_by_user.values())

    @property
    def actions(self) -> int:
        return sum(self.event_count_by_user.values())


async def period_totals(
    session: AsyncSession, *, start_utc: datetime, end_utc: datetime, module_key: str | None = None
) -> PeriodTotals:
    visit_stmt = select(
        UserPageVisit.user_id, func.count(), func.coalesce(func.sum(UserPageVisit.duration_seconds), 0)
    ).where(UserPageVisit.entered_at >= start_utc, UserPageVisit.entered_at < end_utc)
    if module_key and module_key != "all":
        visit_stmt = visit_stmt.where(UserPageVisit.module_key == module_key)
    visit_rows = (await session.execute(visit_stmt.group_by(UserPageVisit.user_id))).all()
    event_stmt = (
        select(AuditEvent.actor_id, func.count())
        .where(*_business_event_conditions(start_utc, end_utc, module_key=module_key, user_id=None))
        .group_by(AuditEvent.actor_id)
    )
    event_rows = (await session.execute(event_stmt)).all()
    return PeriodTotals(
        visit_count_by_user={str(uid): int(cnt) for uid, cnt, _ in visit_rows},
        duration_by_user={str(uid): int(dur) for uid, _, dur in visit_rows},
        event_count_by_user={str(uid): int(cnt) for uid, cnt in event_rows if uid},
    )
