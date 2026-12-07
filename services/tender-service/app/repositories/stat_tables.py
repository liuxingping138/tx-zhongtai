"""本服务库里的每日统计表：同步写、页面读。只碰 tender_db，不碰源库。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import StatDaily, StatDay

DayKey = tuple[str, date]


async def synced_days(session: AsyncSession) -> dict[DayKey, datetime]:
    """已统计过的每一天及统计时间。几千行，同步一次读一遍。"""
    rows = await session.execute(select(StatDay.kind, StatDay.collect_date, StatDay.synced_at))
    return {(kind, day): synced_at for kind, day, synced_at in rows.tuples()}


async def covered_days(session: AsyncSession, date_from: date, date_to: date) -> dict[DayKey, datetime]:
    rows = await session.execute(
        select(StatDay.kind, StatDay.collect_date, StatDay.synced_at).where(
            StatDay.collect_date >= date_from, StatDay.collect_date <= date_to
        )
    )
    return {(kind, day): synced_at for kind, day, synced_at in rows.tuples()}


async def daily_rows(session: AsyncSession, date_from: date, date_to: date) -> list[tuple[str, date, str, int, int]]:
    rows = await session.execute(
        select(StatDaily.kind, StatDaily.collect_date, StatDaily.province, StatDaily.total, StatDaily.processed).where(
            StatDaily.collect_date >= date_from, StatDaily.collect_date <= date_to
        )
    )
    return [tuple(row) for row in rows.tuples()]  # type: ignore[misc]  # 五列与注解一一对应


async def replace_day(
    session: AsyncSession,
    key: DayKey,
    provinces: Iterable[tuple[str, int, int]],
    synced_at: datetime,
) -> None:
    """整天替换：先删这一天的省份行再写，当天同步记录 upsert。调用方负责提交。"""
    kind, day = key
    items: Sequence[tuple[str, int, int]] = list(provinces)
    await session.execute(delete(StatDaily).where(StatDaily.kind == kind, StatDaily.collect_date == day))
    if items:
        await session.execute(
            insert(StatDaily),
            [
                {"kind": kind, "collect_date": day, "province": province, "total": total, "processed": processed}
                for province, total, processed in items
            ],
        )
    values = {
        "kind": kind,
        "collect_date": day,
        "total": sum(item[1] for item in items),
        "processed": sum(item[2] for item in items),
        "synced_at": synced_at,
    }
    stmt = insert(StatDay).values(values)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[StatDay.kind, StatDay.collect_date],
            set_={"total": stmt.excluded.total, "processed": stmt.excluded.processed, "synced_at": synced_at},
        )
    )
