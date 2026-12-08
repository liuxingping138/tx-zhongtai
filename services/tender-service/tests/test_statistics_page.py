"""统计页：前天及更早读统计表，今天、昨天和表里没有的天现查；现查按「表 × 采集日」缓存、并行、去重。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from threading import Event, Lock
from time import monotonic

import pytest
from platform_common.errors import DependencyUnavailableError
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from app.application import statistics as stats
from app.core.config import get_settings
from app.domain.queries import StatsQuery

TODAY = date(2026, 11, 20)


class DayReader:
    """按（表，采集日）给结果：现查并行，调用先后不固定。"""

    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []
        self.lock = Lock()

    def select(self, sql, params=()):
        assert sql.startswith("SELECT ")
        with self.lock:
            self.calls.append((sql, params))
        table = "winbid" if "bid_winbid" in sql else "purchaser"
        return self.results.get((table, params[0]), [])


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    stats.shutdown()
    stats._cache.clear()
    stats._inflight.clear()
    monkeypatch.setattr(stats, "_today", lambda: TODAY)
    yield
    stats.shutdown()
    stats._cache.clear()
    stats._inflight.clear()


def bind(monkeypatch, reader):
    @contextmanager
    def fake_reader(**_kwargs):
        yield reader

    monkeypatch.setattr(stats, "source_reader", fake_reader)


def no_table(monkeypatch, stored=None):
    async def fake_stored(session, date_from, date_to):
        return {key: value for key, value in (stored or {}).items() if date_from <= key[1] <= date_to}

    monkeypatch.setattr(stats, "_stored", fake_stored)


async def test_live_counts_equal_without_double_counting_source(monkeypatch):
    reader = DayReader(
        {
            ("purchaser", "2026-11-19"): [{"province": "北京", "total": 10, "processed": 3}],
            ("winbid", "2026-11-19"): [{"province": "北京", "total": 5, "processed": 2}],
        }
    )
    bind(monkeypatch, reader)
    no_table(monkeypatch)
    query = StatsQuery(date_from="2026-11-19", date_to="2026-11-20")
    result = await stats.get_statistics(None, query)
    assert result["daily"][0] == {
        "date": "2026-11-19",
        "end": "2026-11-19",
        "days": 1,
        "period_days": 1,
        "purchaser": 10,
        "winbid": 5,
        "tagged": 5,
        "enriched": 5,
        "scenario": 0,
    }
    assert result["daily"][1]["purchaser"] == result["daily"][1]["tagged"] == 0
    assert result["granularity"] == "day"
    assert result["days"] == 2
    assert result["provinces"][0]["tagged"] == 5
    assert result["provinces"][0]["purchaser_passed"] == 3
    assert result["provinces"][0]["winbid_passed"] == 2
    assert await stats.get_statistics(None, query) == result
    assert len(reader.calls) == 4
    assert all("approval" not in sql for sql, _ in reader.calls)


async def test_stored_days_skip_the_source_and_report_their_sync_time(monkeypatch):
    reader = DayReader({("purchaser", "2026-11-19"): [{"province": None, "total": 4, "processed": 1}]})
    bind(monkeypatch, reader)
    synced = datetime(2026, 11, 19, 15, 0, tzinfo=UTC)
    stored = {
        ("purchaser", date(2026, 11, 18)): ([{"province": "", "total": 7, "processed": 2}], synced),
        ("winbid", date(2026, 11, 18)): ([], synced),
        ("purchaser", date(2026, 11, 17)): ([{"province": "上海", "total": 1, "processed": 0}], synced),
        # 昨天就算表里有（23:00 之后），也照样现查：页面口径是前天及更早读表
        ("purchaser", date(2026, 11, 19)): ([{"province": "错", "total": 999, "processed": 0}], synced),
    }
    no_table(monkeypatch, stored)
    result = await stats.get_statistics(None, StatsQuery(date_from="2026-11-17", date_to="2026-11-19"))
    queried = sorted((("winbid" if "winbid" in sql else "purchaser"), params[0]) for sql, params in reader.calls)
    assert queried == [("purchaser", "2026-11-19"), ("winbid", "2026-11-17"), ("winbid", "2026-11-19")]
    assert [row["purchaser"] for row in result["daily"]] == [1, 7, 4]
    assert {row["province"] for row in result["provinces"]} == {"上海", "未填写省份"}
    assert result["as_of"] == synced.astimezone(stats.BEIJING).isoformat()


async def test_table_failure_falls_back_to_live(monkeypatch):
    reader = DayReader()
    bind(monkeypatch, reader)

    async def broken(session, date_from, date_to):
        raise OperationalError("SELECT", {}, Exception("down"))

    class Session:
        rolled_back = False

        async def rollback(self):
            self.rolled_back = True

    session = Session()
    monkeypatch.setattr(stats, "_stored", broken)
    await stats.get_statistics(session, StatsQuery(date_from="2026-11-10", date_to="2026-11-10"))
    assert len(reader.calls) == 2
    assert session.rolled_back


async def test_future_only_ranges_never_touch_the_table(monkeypatch):
    async def must_not_run(session, date_from, date_to):
        raise AssertionError("今天、昨天不读表")

    monkeypatch.setattr(stats, "_stored", must_not_run)
    assert await stats.stored_snapshots(None, date(2026, 11, 19), date(2026, 11, 20)) == {}


async def test_stored_groups_table_rows_and_keeps_empty_days(monkeypatch):
    synced = datetime(2026, 11, 19, 15, 0, tzinfo=UTC)

    async def covered(session, date_from, date_to):
        return {("purchaser", date(2026, 11, 10)): synced, ("winbid", date(2026, 11, 10)): synced}

    async def rows(session, date_from, date_to):
        return [("purchaser", date(2026, 11, 10), "北京", 3, 1), ("purchaser", date(2026, 11, 10), "", 2, 0)]

    monkeypatch.setattr(stats.stat_tables, "covered_days", covered)
    monkeypatch.setattr(stats.stat_tables, "daily_rows", rows)
    stored = await stats.stored_snapshots(None, date(2026, 11, 10), date(2026, 11, 20))
    assert stored["winbid", date(2026, 11, 10)] == ([], synced)
    assert [row["province"] for row in stored["purchaser", date(2026, 11, 10)][0]] == ["北京", ""]


async def test_warm_recent_prefetches_days_missing_from_the_table(monkeypatch):
    reader = DayReader()
    bind(monkeypatch, reader)
    synced = datetime(2026, 11, 19, 15, 0, tzinfo=UTC)
    no_table(monkeypatch, {(kind, date(2026, 11, d)): ([], synced) for kind in stats.KINDS for d in range(14, 19)})
    await stats.warm_recent(None)
    for future in list(stats._inflight.values()):
        future.result(timeout=2)
    assert sorted(params[0] for _, params in reader.calls) == ["2026-11-19", "2026-11-19", "2026-11-20", "2026-11-20"]
    await stats.get_statistics(None, StatsQuery(date_from="2026-11-14", date_to="2026-11-20"))
    assert len(reader.calls) == 4
    # 快过期的由预热提前刷新，页面照常读缓存。
    old = stats._cache["purchaser", TODAY]
    stats._cache["purchaser", TODAY] = stats._Snapshot(old.rows, old.at - 250, old.as_of)
    await stats.warm_recent(None)
    for future in list(stats._inflight.values()):
        future.result(timeout=2)
    assert len(reader.calls) == 5


def test_history_days_cache_longer_than_recent_days():
    settings = get_settings()
    assert stats._ttl(TODAY) == stats._ttl(date(2026, 11, 19)) == settings.stats_cache_seconds
    assert stats._ttl(date(2026, 11, 18)) == settings.stats_history_cache_seconds


def test_same_day_live_queries_coalesce_and_errors_do_not_poison(monkeypatch):
    started, gate = Event(), Event()
    calls = []

    def slow_query(kind, day):
        calls.append((kind, day))
        if day == date(2026, 11, 1):
            started.set()
            assert gate.wait(timeout=3)
        return stats._Snapshot(rows=[], at=monotonic(), as_of=datetime(2026, 11, 1, tzinfo=UTC))

    monkeypatch.setattr(stats, "_query_day", slow_query)
    a = [("purchaser", date(2026, 11, 1))]
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(stats._live, a)
        assert started.wait(timeout=2)
        # 另一天不会被第一个查询卡住；同一天的并发请求等同一次查询。
        assert pool.submit(stats._live, [("purchaser", date(2026, 11, 2))]).result(timeout=2)
        second = pool.submit(stats._live, a)
        gate.set()
        assert first.result(timeout=3) == second.result(timeout=3)
    assert calls.count(("purchaser", date(2026, 11, 1))) == 1

    attempts = []

    def failing(kind, day):
        attempts.append(day)
        raise DependencyUnavailableError("源库忙")

    monkeypatch.setattr(stats, "_query_day", failing)
    key = [("purchaser", date(2026, 11, 3))]
    for _ in range(2):
        with pytest.raises(DependencyUnavailableError, match="源库忙"):
            stats._live(key)
    assert len(attempts) == 2

    monkeypatch.setattr(stats, "_MAX_INFLIGHT", 0)
    with pytest.raises(DependencyUnavailableError, match="查询较多"):
        stats._live([("purchaser", date(2026, 11, 4))])


def test_slow_live_query_reports_and_keeps_running(monkeypatch):
    gate = Event()

    def slow(kind, day):
        gate.wait(timeout=3)
        return stats._Snapshot(rows=[], at=monotonic(), as_of=datetime(2026, 11, 1, tzinfo=UTC))

    monkeypatch.setattr(stats, "_query_day", slow)
    monkeypatch.setattr(stats, "_DEADLINE_SECONDS", 0.05)
    with pytest.raises(DependencyUnavailableError, match="后台继续统计"):
        stats._live([("winbid", date(2026, 11, 5))])
    gate.set()
    stats._inflight["winbid", date(2026, 11, 5)].result(timeout=2)


def test_live_query_reads_one_day_from_the_raw_table(monkeypatch):
    reader = DayReader({("winbid", "2026-11-05"): [{"province": "北京", "total": 1, "processed": 0}]})
    bind(monkeypatch, reader)
    snapshot = stats._query_day("winbid", date(2026, 11, 5))
    assert snapshot.rows == [{"province": "北京", "total": 1, "processed": 0}]
    assert reader.calls[0][1] == ("2026-11-05",)


def test_stats_query_accepts_366_days_and_rejects_367():
    ok = StatsQuery(date_from="2024-01-01", date_to="2024-12-31")
    assert (ok.date_to - ok.date_from).days + 1 == 366
    with pytest.raises(ValidationError, match="366"):
        StatsQuery(date_from="2024-01-01", date_to="2025-01-01")


async def test_long_range_aggregates_by_week_and_month_from_stored_table(monkeypatch):
    synced = datetime(2026, 11, 19, 15, 0, tzinfo=UTC)
    start = date(2026, 7, 1)
    days = [start + timedelta(days=offset) for offset in range(132)]
    stored = {}
    for day in days:
        stored[("purchaser", day)] = ([{"province": "广东", "total": 2, "processed": 1}], synced)
        stored[("winbid", day)] = ([{"province": "广东", "total": 1, "processed": 0}], synced)
    no_table(monkeypatch, stored)

    # 40 天 -> 按自然周聚合：10-01 是周四，第一段只有 4 天；11-09 是周一，最后一段只有 1 天
    week_res = await stats.get_statistics(None, StatsQuery(date_from="2026-10-01", date_to="2026-11-09"))
    assert week_res["granularity"] == "week"
    assert week_res["days"] == 40
    first, second, last = week_res["daily"][0], week_res["daily"][1], week_res["daily"][-1]
    assert (first["date"], first["end"], first["days"], first["period_days"]) == ("2026-10-01", "2026-10-04", 4, 7)
    assert (second["date"], second["end"], second["days"]) == ("2026-10-05", "2026-10-11", 7)
    assert (last["date"], last["end"], last["days"]) == ("2026-11-09", "2026-11-09", 1)
    assert sum(row["days"] for row in week_res["daily"]) == 40
    assert sum(row["purchaser"] for row in week_res["daily"]) == 80
    assert sum(row["winbid"] for row in week_res["daily"]) == 40
    assert week_res["provinces"][0]["purchaser"] == 80
    assert week_res["provinces"][0]["purchaser_passed"] == 40

    # 130 天 -> 按月聚合
    month_res = await stats.get_statistics(None, StatsQuery(date_from="2026-07-01", date_to="2026-11-07"))
    assert month_res["granularity"] == "month"
    assert month_res["days"] == 130
    assert [row["date"] for row in month_res["daily"]] == [
        "2026-07-01",
        "2026-08-01",
        "2026-09-01",
        "2026-10-01",
        "2026-11-01",
    ]
    assert [(row["days"], row["period_days"]) for row in month_res["daily"]][-2:] == [(31, 31), (7, 30)]
    assert month_res["daily"][-1]["end"] == "2026-11-07"
    assert month_res["daily"][0]["purchaser"] == 62  # 7 月 31 天 * 2
    assert sum(row["tagged"] for row in month_res["daily"]) == 130


async def test_long_range_rejects_live_fallback_when_too_many_days_missing(monkeypatch):
    reader = DayReader()
    bind(monkeypatch, reader)
    no_table(monkeypatch, {})
    with pytest.raises(DependencyUnavailableError, match="尚未进入统计表"):
        await stats.get_statistics(None, StatsQuery(date_from="2026-10-01", date_to="2026-11-09"))
    assert reader.calls == []


async def test_long_range_says_the_stat_db_is_down_instead_of_waiting_for_backfill(monkeypatch):
    reader = DayReader()
    bind(monkeypatch, reader)

    async def broken(session, date_from, date_to):
        raise OperationalError("SELECT", {}, Exception("down"))

    class Session:
        async def rollback(self):
            return None

    monkeypatch.setattr(stats, "_stored", broken)
    with pytest.raises(DependencyUnavailableError, match="统计库暂时连不上") as caught:
        await stats.get_statistics(Session(), StatsQuery(date_from="2026-10-01", date_to="2026-11-09"))
    assert "回填" not in str(caught.value)
    assert reader.calls == []
