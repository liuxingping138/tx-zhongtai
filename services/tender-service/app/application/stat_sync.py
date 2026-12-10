"""招中标统计同步：tender-worker 每晚把原始表按「采集日 × 省份」的聚合算好写进 tender_db，页面前天及更早直接读表。

口径和现查完全一样（原始表、按 collect_date 分日、状态 1 算已处理），只是提前算好。难点是原始表的状态每天
由已通过表回写、历史采集日的已处理数会变，而原始表没有可靠的修改时间（update_date 不随状态变）。所以每次重算：

1. 最近 ``stats_recent_days`` 个采集日（人工处理、回写多半落在近期）；
2. 已通过表 ``stats_signal_days`` 天内新建或更新过的项目所在的采集日（回原始表取采集日期；回写晚于已通过表，
   往回看几天盖住延迟，不按水位只看上次以后的）；
3. 还没统计过的采集日（首次回填，中断后下次接着补）；
4. 其余按最久没算的轮着重算约 1/7，一周把全部历史过一遍，兜住状态改回 0、记录删除这类发现不了的变化。

只读源库：一天一条 ``collect_date = ?`` 的分组查询（代理按天路由，整表 GROUP BY 跑不出来）。
每算完一天就整天替换、单独提交，中断了已算的不丢。
"""

from __future__ import annotations

import asyncio
import math
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, cast

from platform_common.clock import BEIJING, utcnow
from platform_common.columns import pg_text
from platform_common.errors import DependencyUnavailableError
from platform_common.logging_setup import get_logger
from platform_common.scheduler import UserFacingError

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.source import Reader, Row, source_reader
from app.domain.fields import Kind
from app.repositories import stat_tables, statistics
from app.repositories.stat_tables import DayKey

logger = get_logger(__name__)

KINDS: tuple[Kind, ...] = ("purchaser", "winbid")
# 每次轮着重算的份额：一周把全部历史采集日过一遍。
ROTATION_DAYS = 7
_ID_CHUNK = 200
# 历史批量导数峰日单日可达百万行，整天 GROUP BY 回表会超过 120s 读超时；超阈值时按主键范围二分分段聚合。
_CHUNK_THRESHOLD = 100_000
_CHUNK_ROWS = 50_000
SOURCE_NOT_CONFIGURED = "招中标数据源尚未配置（TENDER_MYSQL_HOST），不能同步统计"
PARTIAL_FAILURE = "部分采集日统计失败"
PUBLIC_ERRORS = (PARTIAL_FAILURE,)


@dataclass
class Plan:
    """这次要重算哪些（表，采集日），按原因分开计数，写进执行记录。"""

    keys: list[DayKey] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    date_from: date | None = None
    date_to: date | None = None


def as_date(value: object) -> date | None:
    """源库日期列多是 varchar：只认 YYYY-MM-DD 开头的，空串、乱写的跳过。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()[:10]
        # 按天统计用的是 collect_date = 'YYYY-MM-DD'：20261201 这类写法查不到，也不认。
        if len(text) != len("2026-12-01") or text[4] != "-" or text[7] != "-":
            return None
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    return None


def province_rows(rows: list[Row]) -> list[tuple[str, int, int]]:
    """源库分组结果 → (省份, 入库数, 已处理数)。NULL 和空串页面上都是「未填写省份」，合成一行。"""
    merged: dict[str, list[int]] = {}
    for row in rows:
        counts = merged.setdefault(pg_text(row["province"]), [0, 0])
        counts[0] += int(row["total"] or 0)
        counts[1] += int(row["processed"] or 0)
    return [(province, total, processed) for province, (total, processed) in merged.items()]


def plan_days(
    *,
    today: date,
    first: date | None,
    synced: dict[DayKey, datetime],
    signal: set[DayKey],
    recent_days: int,
) -> Plan:
    """统计表只算到昨天；今天还在入库，页面现查。"""
    last = today - timedelta(days=1)
    if first is None or first > last:
        return Plan(counts={"recent": 0, "signal": 0, "backfill": 0, "rotation": 0})
    days = [last - timedelta(days=offset) for offset in range((last - first).days + 1)]  # 新的在前
    every: list[DayKey] = [(kind, day) for day in days for kind in KINDS]
    recent_from = last - timedelta(days=recent_days - 1)
    chosen: dict[DayKey, str] = {}
    for key in every:
        if key[1] >= recent_from:
            chosen[key] = "recent"
    for key in sorted(signal, key=lambda item: (item[1], item[0]), reverse=True):
        if first <= key[1] <= last:
            chosen.setdefault(key, "signal")
    for key in every:
        if key not in synced:
            chosen.setdefault(key, "backfill")
    rest = sorted((key for key in every if key not in chosen), key=lambda key: synced[key])
    for key in rest[: math.ceil(len(every) / ROTATION_DAYS)]:
        chosen[key] = "rotation"
    counts = dict.fromkeys(("recent", "signal", "backfill", "rotation"), 0)
    for reason in chosen.values():
        counts[reason] += 1
    return Plan(keys=list(chosen), counts=counts, date_from=first, date_to=last)


def earliest() -> date | None:
    with source_reader(counting=True) as reader:
        found = [as_date(statistics.earliest_collect_date(reader, kind)) for kind in KINDS]
    valid = [day for day in found if day is not None]
    return min(valid) if valid else None


def signal_keys(since: date) -> set[DayKey]:
    """已通过表 since 以来有变动的项目落在原始表哪些采集日。两边的日期都算上：多算一天没关系，漏了才是问题。"""
    keys: set[DayKey] = set()
    with source_reader(counting=True) as reader:
        for kind in KINDS:
            rows = statistics.approval_changes(reader, kind, f"{since.isoformat()} 00:00:00")
            days = {day for row in rows if (day := as_date(row["collect_date"])) is not None}
            ids: set[str] = set()
            for row in rows:
                value = row["project_content_id"]
                if value is not None and str(value).strip():
                    ids.update({str(value), str(value).strip()})
            ordered = sorted(ids)
            for start in range(0, len(ordered), _ID_CHUNK):
                for row in statistics.raw_collect_dates(reader, kind, ordered[start : start + _ID_CHUNK]):
                    if (day := as_date(row["collect_date"])) is not None:
                        days.add(day)
            keys.update((kind, day) for day in days)
    return keys


def _split_id_ranges(reader: Reader, kind: Kind, day: date, lo: int, hi: int, total: int) -> list[tuple[int, int]]:
    """按主键区间二分切分超大采集日，确保每片行数 <= _CHUNK_ROWS，避免单条 SQL 超时或阻塞代理。"""
    if total <= 0:
        return []
    if total <= _CHUNK_ROWS or lo >= hi:
        return [(lo, hi)]
    mid = (lo + hi) // 2
    left = statistics.day_id_count(reader, kind, day, lo, mid)
    right = total - left
    return _split_id_ranges(reader, kind, day, lo, mid, left) + _split_id_ranges(reader, kind, day, mid + 1, hi, right)


def query_day(key: DayKey) -> list[tuple[str, int, int]]:
    kind, day = key
    typed_kind = cast(Kind, kind)
    with source_reader(counting=True) as reader:
        total, lo, hi = statistics.day_span(reader, typed_kind, day)
        if total <= 0:
            return []
        if total <= _CHUNK_THRESHOLD or lo is None or hi is None:
            return province_rows(statistics.daily(reader, typed_kind, day))
        rows: list[Row] = []
        for chunk_lo, chunk_hi in _split_id_ranges(reader, typed_kind, day, lo, hi, total):
            rows.extend(statistics.daily_id_range(reader, typed_kind, day, chunk_lo, chunk_hi))
        return province_rows(rows)


async def _compute(keys: list[DayKey], *, parallel: int) -> int:
    """并行查源库、逐天写库提交；返回失败的天数。源库查不出来的跳过，写库失败直接抛出（整次重试）。"""
    gate = asyncio.Semaphore(parallel)
    failed = 0

    async def one(key: DayKey) -> None:
        nonlocal failed
        async with gate:
            try:
                provinces = await asyncio.to_thread(query_day, key)
            except DependencyUnavailableError:
                failed += 1
                logger.warning("tender_stats_day_failed", kind=key[0], day=key[1].isoformat())
                return
        async with SessionLocal() as session:
            await stat_tables.replace_day(session, key, provinces, utcnow())
            await session.commit()

    # TaskGroup：写库出错时取消其余的，不让它们在这次执行记成失败之后还在后台写。
    try:
        async with asyncio.TaskGroup() as group:
            for key in keys:
                group.create_task(one(key))
    except ExceptionGroup as exc:
        raise exc.exceptions[0] from exc
    return failed


async def run(_batch: uuid.UUID) -> dict[str, Any]:
    settings = get_settings()
    if not settings.mysql_host:
        raise UserFacingError(SOURCE_NOT_CONFIGURED)
    today = utcnow().astimezone(BEIJING).date()
    first = settings.stats_start_date or await asyncio.to_thread(earliest)
    async with SessionLocal() as session:
        synced = await stat_tables.synced_days(session)
    signal = await asyncio.to_thread(signal_keys, today - timedelta(days=settings.stats_signal_days))
    plan = plan_days(today=today, first=first, synced=synced, signal=signal, recent_days=settings.stats_recent_days)
    failed = await _compute(plan.keys, parallel=settings.stats_parallel)
    summary: dict[str, Any] = {
        "date_from": plan.date_from.isoformat() if plan.date_from else None,
        "date_to": plan.date_to.isoformat() if plan.date_to else None,
        "days_synced": len(plan.keys) - failed,
        **plan.counts,
    }
    logger.info("tender_stats_synced", failed=failed, **summary)
    if failed:
        raise RuntimeError(f"{PARTIAL_FAILURE}：{failed} 个（表 × 采集日），已统计的已保存，稍后自动重试")
    return summary
