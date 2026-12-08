"""招中标统计页：前天及更早读 tender-worker 每晚算好的统计表，今天、昨天（以及表里还没有的天）现查源库。

现查部分按「表 × 采集日」缓存在内存里，并行查询、后台预热最近几天；口径和统计表一致（原始表、按采集日、
状态 1 算已处理）。统计表读不出来时整段退回现查，页面照常能用，只是慢。
"""

import asyncio
import calendar
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from threading import Lock
from time import monotonic
from typing import Literal, cast

from platform_common.clock import BEIJING, utcnow
from platform_common.errors import DependencyUnavailableError
from platform_common.logging_setup import get_logger
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.source import Row, source_reader
from app.domain.fields import Kind
from app.domain.queries import MAX_LIVE_STATS_DAYS, StatsQuery
from app.repositories import stat_tables, statistics

Granularity = Literal["day", "week", "month"]
_WEEK_MAX_DAYS = 120

logger = get_logger(__name__)

KINDS: tuple[Kind, ...] = ("purchaser", "winbid")
# 和前端默认的「近 7 天」一致：第一次进页面直接命中缓存。
WARM_DAYS = 7
# 后台预热每 60 秒一轮，提前这么久刷新，页面看到的缓存不会恰好过期。
_REFRESH_AHEAD = 120.0
_DEADLINE_SECONDS = 90.0
_MAX_CACHE_ENTRIES = 512
# 一个 31 天区间要 62 条单天查询；在途过多（有人连续换很多个历史区间）时回 503，不无限排队压源库。
_MAX_INFLIGHT = 160

_DayKey = tuple[Kind, date]


@dataclass(frozen=True)
class _Snapshot:
    rows: list[Row]
    at: float
    as_of: datetime


_cache: OrderedDict[_DayKey, _Snapshot] = OrderedDict()
_inflight: dict[_DayKey, Future[_Snapshot]] = {}
_lock = Lock()
_executor: ThreadPoolExecutor | None = None


def _today() -> date:
    return utcnow().astimezone(BEIJING).date()


def _ttl(day: date) -> float:
    """今天、昨天还在入库和处理，按短缓存；更早的日期变化慢，缓存久一些。"""
    settings = get_settings()
    if day >= _today() - timedelta(days=1):
        return float(settings.stats_cache_seconds)
    return float(max(settings.stats_history_cache_seconds, settings.stats_cache_seconds))


def _pool() -> ThreadPoolExecutor:
    global _executor  # noqa: PLW0603  服务关闭后线程池置空，测试复启 lifespan 时按需重建
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=get_settings().stats_parallel, thread_name_prefix="tender-stats")
    return _executor


def shutdown() -> None:
    global _executor
    with _lock:
        pool, _executor = _executor, None
    if pool is not None:
        pool.shutdown(wait=False, cancel_futures=True)


def _query_day(kind: Kind, day: date) -> _Snapshot:
    with source_reader() as reader:
        rows = statistics.daily(reader, kind, day)
    return _Snapshot(rows=rows, at=monotonic(), as_of=utcnow())


def _settle(key: _DayKey, future: Future[_Snapshot]) -> None:
    with _lock:
        if _inflight.get(key) is future:
            del _inflight[key]
        if future.cancelled() or future.exception() is not None:
            # 失败不进缓存，下次请求或下一轮预热重新查。
            return
        _cache[key] = future.result()
        _cache.move_to_end(key)
        while len(_cache) > _MAX_CACHE_ENTRIES:
            _cache.popitem(last=False)


def _day_future(kind: Kind, day: date, *, refresh_ahead: float = 0.0) -> Future[_Snapshot]:
    """取一天的聚合：缓存未过期直接给；同一天已在查就等同一次查询；否则交给线程池。"""
    key = (kind, day)
    ttl = _ttl(day)
    with _lock:
        cached = _cache.get(key)
        if cached is not None and monotonic() - cached.at < ttl - min(refresh_ahead, ttl / 2):
            done: Future[_Snapshot] = Future()
            done.set_result(cached)
            return done
        running = _inflight.get(key)
        if running is not None:
            return running
        if len(_inflight) >= _MAX_INFLIGHT:
            raise DependencyUnavailableError("当前统计查询较多，请稍后重试")
        future = _pool().submit(_query_day, kind, day)
        _inflight[key] = future
    future.add_done_callback(lambda done_future: _settle(key, done_future))
    return future


def stored_until() -> date:
    """统计表每晚算到当天的前一天，所以白天能用的是前天及更早；今天、昨天现查。"""
    return _today() - timedelta(days=2)


async def _stored(session: AsyncSession, date_from: date, date_to: date) -> dict[_DayKey, tuple[list[Row], datetime]]:
    covered = await stat_tables.covered_days(session, date_from, date_to)
    grouped: dict[tuple[str, date], list[Row]] = {}
    for kind, day, province, total, processed in await stat_tables.daily_rows(session, date_from, date_to):
        grouped.setdefault((kind, day), []).append({"province": province, "total": total, "processed": processed})
    # 库里的 kind 只会由同步写成 KINDS 之一。
    return {cast(_DayKey, key): (grouped.get(key, []), synced_at) for key, synced_at in covered.items()}


async def stored_snapshots(
    session: AsyncSession, date_from: date, date_to: date
) -> dict[_DayKey, tuple[list[Row], datetime]] | None:
    """统计表里能用的天；表读不出来（库连不上）时返回 None，调用方据此整段退回现查、提示统计库异常。"""
    until = min(date_to, stored_until())
    if date_from > until:
        return {}
    try:
        return await _stored(session, date_from, until)
    except (SQLAlchemyError, OSError):
        logger.warning("tender_stat_table_unavailable", exc_info=True)
        # 出错的事务要先回滚，否则请求结束时的提交会把这次退回现查变成 500。
        with suppress(SQLAlchemyError, OSError):
            await session.rollback()
        return None


async def warm_recent(session: AsyncSession) -> None:
    """后台预热最近几天里统计表没有的（今天、昨天，以及同步还没跑到的）：只提交、不等待；快过期的提前刷新。"""
    today = _today()
    start = today - timedelta(days=WARM_DAYS - 1)
    stored = await stored_snapshots(session, start, today) or {}
    for offset in range(WARM_DAYS):
        day = today - timedelta(days=offset)
        for kind in KINDS:
            if (kind, day) not in stored:
                _day_future(kind, day, refresh_ahead=_REFRESH_AHEAD)


def _point(label: str, value: str) -> Row:
    row: Row = {label: value, "purchaser": 0, "winbid": 0, "tagged": 0, "enriched": 0, "scenario": 0}
    if label == "province":
        row["purchaser_passed"] = 0
        row["winbid_passed"] = 0
    return row


def _live(keys: list[_DayKey]) -> dict[_DayKey, tuple[list[Row], datetime]]:
    """现查这些天：先全部提交再等，线程池里并行跑；超时的查询仍在后台跑完并进缓存，稍后重试就快了。"""
    futures = {key: _day_future(*key) for key in keys}
    deadline = monotonic() + _DEADLINE_SECONDS
    result: dict[_DayKey, tuple[list[Row], datetime]] = {}
    for key, future in futures.items():
        try:
            snapshot = future.result(timeout=max(0.0, deadline - monotonic()))
        except TimeoutError as exc:
            raise DependencyUnavailableError("该日期范围查询较慢，已在后台继续统计，请稍后刷新") from exc
        result[key] = (snapshot.rows, snapshot.as_of)
    return result


def _granularity(day_count: int) -> Granularity:
    if day_count <= MAX_LIVE_STATS_DAYS:
        return "day"
    if day_count <= _WEEK_MAX_DAYS:
        return "week"
    return "month"


def _period(day: date, granularity: Granularity) -> tuple[date, int]:
    """这一天所在的那一段（周一起的自然周、自然月）：起始日和整段天数。"""
    if granularity == "day":
        return day, 1
    if granularity == "week":
        return day - timedelta(days=day.weekday()), 7
    return day.replace(day=1), calendar.monthrange(day.year, day.month)[1]


def _too_many_missing(count: int, *, table_down: bool) -> str:
    if table_down:
        return (
            f"招中标统计库暂时连不上，超过 {MAX_LIVE_STATS_DAYS} 天的区间要等它恢复；"
            f"可以先选不超过 {MAX_LIVE_STATS_DAYS} 天的范围（直接查源库）"
        )
    return (
        f"所选区间有 {count} 天尚未进入统计表，请等待「招中标统计同步」回填完成后再查，"
        f"或先选择不超过 {MAX_LIVE_STATS_DAYS} 天的范围"
    )


async def get_statistics(session: AsyncSession, query: StatsQuery) -> Row:
    days = [query.date_from + timedelta(days=offset) for offset in range((query.date_to - query.date_from).days + 1)]
    stored = await stored_snapshots(session, query.date_from, query.date_to)
    snapshots = stored or {}
    missing = [(kind, day) for day in days for kind in KINDS if (kind, day) not in snapshots]
    if missing:
        missing_days = {day for _, day in missing}
        if len(missing_days) > MAX_LIVE_STATS_DAYS:
            raise DependencyUnavailableError(_too_many_missing(len(missing_days), table_down=stored is None))
        snapshots = {**snapshots, **await asyncio.to_thread(_live, missing)}
    return _compose(query, days, snapshots)


def _compose(query: StatsQuery, days: list[date], snapshots: dict[_DayKey, tuple[list[Row], datetime]]) -> Row:
    granularity = _granularity(len(days))
    buckets: dict[str, Row] = {}
    provinces: dict[str, Row] = {}
    for day in days:
        # 周、月按自然周（周一起）、自然月分段。区间首尾常常不满一整段：
        # days / period_days 交给页面标出来，算均值时排除。
        start, period_days = _period(day, granularity)
        point = buckets.get(start.isoformat())
        if point is None:
            point = buckets[start.isoformat()] = _point("date", day.isoformat())
            point.update(days=0, period_days=period_days)
        point["end"] = day.isoformat()
        point["days"] += 1
        for kind in KINDS:
            for row in snapshots[kind, day][0]:
                name = str(row["province"] or "未填写省份")
                province = provinces.setdefault(name, _point("province", name))
                processed = int(row["processed"] or 0)
                for target in (point, province):
                    target[kind] += int(row["total"])
                    target["tagged"] += processed
                    target["enriched"] += processed
                province[f"{kind}_passed"] += processed
    # 统计时间取用到的数据里最早的那份，不把统计表或缓存里的旧数据说成刚算的。
    as_of = min(item[1] for item in snapshots.values())
    return {
        "daily": list(buckets.values()),
        "provinces": sorted(provinces.values(), key=lambda row: row["purchaser"] + row["winbid"], reverse=True),
        "date_from": query.date_from.isoformat(),
        "date_to": query.date_to.isoformat(),
        "granularity": granularity,
        "days": len(days),
        "as_of": as_of.astimezone(BEIJING).isoformat(),
    }
