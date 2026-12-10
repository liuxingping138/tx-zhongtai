"""统计同步：每晚重算哪些采集日、怎么找出已通过表有变动的日期、源库失败时已算的不丢。"""

from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, date, datetime, timedelta

import pytest
from platform_common.errors import DependencyUnavailableError
from platform_common.scheduler import UserFacingError

from app.application import stat_sync
from app.core.config import get_settings

TODAY = date(2026, 12, 7)
OLD = datetime(2026, 11, 1, tzinfo=UTC)


class Reader:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def select(self, sql, params=()):
        assert sql.startswith("SELECT ")
        self.calls.append((sql, params))
        return self.handler(sql, params)


def bind(monkeypatch, reader):
    seen = []

    @contextmanager
    def fake_reader(**kwargs):
        seen.append(kwargs)
        yield reader

    monkeypatch.setattr(stat_sync, "source_reader", fake_reader)
    return seen


def test_as_date_accepts_source_formats_and_skips_garbage():
    assert stat_sync.as_date("2026-12-01") == date(2026, 12, 1)
    assert stat_sync.as_date(" 2026-12-01 08:00:00") == date(2026, 12, 1)
    assert stat_sync.as_date(datetime(2026, 12, 1, 8)) == date(2026, 12, 1)
    assert stat_sync.as_date(date(2026, 12, 1)) == date(2026, 12, 1)
    assert stat_sync.as_date("") is None and stat_sync.as_date("20261201") is None and stat_sync.as_date(None) is None


def test_null_and_blank_provinces_merge_into_one_row():
    rows = [
        {"province": None, "total": 2, "processed": 1},
        {"province": "", "total": 3, "processed": None},
        {"province": "北京", "total": 5, "processed": 5},
    ]
    assert stat_sync.province_rows(rows) == [("", 5, 1), ("北京", 5, 5)]


def test_first_run_backfills_everything_up_to_yesterday():
    plan = stat_sync.plan_days(today=TODAY, first=date(2026, 12, 1), synced={}, signal=set(), recent_days=3)
    assert plan.date_to == date(2026, 12, 6) and plan.date_from == date(2026, 12, 1)
    assert len(plan.keys) == 12 and plan.keys[0] == ("purchaser", date(2026, 12, 6))
    assert plan.counts == {"recent": 6, "signal": 0, "backfill": 6, "rotation": 0}


def test_daily_run_recomputes_recent_signal_and_a_seventh_of_the_rest():
    first = date(2026, 10, 9)  # 到 12-06 共 59 天，两张表 118 个
    days = [first + timedelta(days=offset) for offset in range(59)]
    synced = {(kind, day): OLD + timedelta(minutes=index) for index, day in enumerate(days) for kind in stat_sync.KINDS}
    synced.pop(("winbid", date(2026, 10, 20)))  # 上次没算成功的
    signal = {("purchaser", date(2026, 10, 12)), ("purchaser", date(2027, 1, 1)), ("winbid", date(2026, 12, 5))}
    plan = stat_sync.plan_days(today=TODAY, first=first, synced=synced, signal=signal, recent_days=30)
    assert plan.counts == {"recent": 60, "signal": 1, "backfill": 1, "rotation": 17}
    assert ("purchaser", date(2026, 10, 12)) in plan.keys and ("winbid", date(2026, 10, 20)) in plan.keys
    rotated = plan.keys[-17:]
    # 轮换挑最久没算的：最早的那几天
    assert ("purchaser", first) in rotated and ("winbid", first) in rotated
    assert len(set(plan.keys)) == len(plan.keys)


def test_nothing_to_do_when_source_is_empty_or_starts_today():
    for first in (None, TODAY):
        plan = stat_sync.plan_days(today=TODAY, first=first, synced={}, signal=set(), recent_days=30)
        assert plan.keys == [] and plan.date_from is None


def test_earliest_takes_the_older_of_the_two_raw_tables(monkeypatch):
    def handler(sql, params):
        assert "MIN(collect_date)" in sql and params == ("2000-01-01",) and "approval" not in sql
        return [{"first": "2021-03-01" if "purchaser" in sql else "2020-05-06"}]

    seen = bind(monkeypatch, Reader(handler))
    assert stat_sync.earliest() == date(2020, 5, 6)
    assert seen == [{"counting": True}]
    bind(monkeypatch, Reader(lambda sql, params: [{"first": None}]))
    assert stat_sync.earliest() is None


def test_signal_maps_approval_changes_back_to_raw_collect_dates(monkeypatch):
    ids = [f"id-{index}" for index in range(250)]

    def handler(sql, params):
        if "approval" in sql:
            assert "update_time >= %s OR create_time >= %s" in sql and params == ("2026-11-30 00:00:00",) * 2
            if "purchaser" in sql:
                return [{"project_content_id": pid, "collect_date": "bad"} for pid in ids] + [
                    {"project_content_id": " x1 ", "collect_date": "2026-11-29"},
                    {"project_content_id": None, "collect_date": None},
                ]
            return []
        assert "project_content_id IN" in sql and "approval" not in sql and len(params) <= 200
        return [{"collect_date": "2026-10-01"}, {"collect_date": ""}]

    reader = Reader(handler)
    bind(monkeypatch, reader)
    keys = stat_sync.signal_keys(date(2026, 11, 30))
    assert keys == {("purchaser", date(2026, 10, 1)), ("purchaser", date(2026, 11, 29))}
    looked_up = [value for sql, params in reader.calls if "IN (" in sql for value in params]
    assert {" x1 ", "x1"} <= set(looked_up) and len(looked_up) == 252


def test_query_day_reads_raw_table_grouped_by_province(monkeypatch):
    def handler(sql, params):
        if "MIN(id)" in sql:
            return [{"total": 2, "min_id": 10, "max_id": 20}]
        return [{"province": "北京", "total": 2, "processed": 1}]

    reader = Reader(handler)
    seen = bind(monkeypatch, reader)
    assert stat_sync.query_day(("winbid", date(2026, 12, 1))) == [("北京", 2, 1)]
    assert len(reader.calls) == 2
    assert "bid_winbid_info_dis_pro" in reader.calls[1][0] and reader.calls[1][1] == ("2026-12-01",)
    assert seen == [{"counting": True}]


def test_query_day_skips_empty_day_and_chunks_huge_days_by_id(monkeypatch):
    empty_reader = Reader(lambda sql, params: [{"total": 0, "min_id": None, "max_id": None}])
    bind(monkeypatch, empty_reader)
    assert stat_sync.query_day(("purchaser", date(2024, 3, 10))) == []
    assert len(empty_reader.calls) == 1

    monkeypatch.setattr(stat_sync, "_CHUNK_THRESHOLD", 10)
    monkeypatch.setattr(stat_sync, "_CHUNK_ROWS", 5)

    # 模拟 12 条偏斜分布在 id 1..1000（左半 9 条全落在 251..500，右半 3 条落在 700+）
    records = [(260 + i, "北京" if i % 2 == 0 else "上海", 1 if i < 3 else 0) for i in range(9)] + [
        (700 + i, "北京", 1) for i in range(3)
    ]

    def huge_handler(sql, params):
        if "MIN(id)" in sql:
            return [{"total": len(records), "min_id": 1, "max_id": 1000}]
        if "GROUP BY" not in sql:
            _, lo, hi = params
            return [{"total": sum(1 for rid, _, _ in records if lo <= rid <= hi)}]
        _, lo, hi = params
        grouped: dict[str, list[int]] = {}
        for rid, prov, proc in records:
            if lo <= rid <= hi:
                acc = grouped.setdefault(prov, [0, 0])
                acc[0] += 1
                acc[1] += proc
        return [{"province": p, "total": t, "processed": pr} for p, (t, pr) in grouped.items()]

    huge_reader = Reader(huge_handler)
    bind(monkeypatch, huge_reader)
    result = {p: (t, pr) for p, t, pr in stat_sync.query_day(("winbid", date(2024, 3, 13)))}
    assert result == {"北京": (8, 5), "上海": (4, 1)}
    assert any("id >= %s AND id <= %s GROUP BY" in sql for sql, _ in huge_reader.calls)


class Session:
    def __init__(self, store):
        self.store = store

    async def commit(self):
        self.store["commits"] += 1


def fake_db(monkeypatch, synced):
    store = {"commits": 0, "written": {}}

    @asynccontextmanager
    async def session_local():
        yield Session(store)

    async def fake_synced(session):
        return synced

    async def fake_replace(session, key, provinces, synced_at):
        store["written"][key] = provinces

    monkeypatch.setattr(stat_sync, "SessionLocal", session_local)
    monkeypatch.setattr(stat_sync.stat_tables, "synced_days", fake_synced)
    monkeypatch.setattr(stat_sync.stat_tables, "replace_day", fake_replace)
    return store


@pytest.fixture
def configured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mysql_host", "mysql.example")
    monkeypatch.setattr(settings, "stats_start_date", date(2026, 12, 4))
    monkeypatch.setattr(settings, "stats_recent_days", 3)
    monkeypatch.setattr(stat_sync, "utcnow", lambda: datetime(2026, 12, 7, 15, 0, tzinfo=UTC))
    monkeypatch.setattr(stat_sync, "signal_keys", lambda since: {("winbid", date(2026, 12, 1))})
    return settings


async def test_run_writes_each_day_and_summarises(monkeypatch, configured):
    store = fake_db(monkeypatch, {})
    monkeypatch.setattr(stat_sync, "query_day", lambda key: [("北京", key[1].day, 0)])
    summary = await stat_sync.run(None)
    assert summary == {
        "date_from": "2026-12-04",
        "date_to": "2026-12-06",
        "days_synced": 6,
        "recent": 6,
        "signal": 0,
        "backfill": 0,
        "rotation": 0,
    }
    assert store["commits"] == 6 and store["written"][("purchaser", date(2026, 12, 6))] == [("北京", 6, 0)]


async def test_run_keeps_finished_days_and_fails_for_retry(monkeypatch, configured):
    store = fake_db(monkeypatch, {})

    def flaky(key):
        if key == ("winbid", date(2026, 12, 5)):
            raise DependencyUnavailableError("超时")
        return []

    monkeypatch.setattr(stat_sync, "query_day", flaky)
    with pytest.raises(RuntimeError, match=f"^{stat_sync.PARTIAL_FAILURE}：1 个"):
        await stat_sync.run(None)
    assert len(store["written"]) == 5


async def test_run_finds_start_date_from_source_and_refuses_without_source(monkeypatch, configured):
    store = fake_db(monkeypatch, {})
    monkeypatch.setattr(configured, "stats_start_date", None)
    monkeypatch.setattr(stat_sync, "earliest", lambda: None)
    assert (await stat_sync.run(None))["days_synced"] == 0 and store["commits"] == 0
    monkeypatch.setattr(configured, "mysql_host", "")
    with pytest.raises(UserFacingError, match="数据源尚未配置"):
        await stat_sync.run(None)


def test_blank_start_date_from_compose_means_unset():
    from app.core.config import Settings

    assert Settings(stats_start_date="").stats_start_date is None
    assert Settings(stats_start_date="2021-01-01").stats_start_date == date(2021, 1, 1)


async def test_a_failed_write_stops_the_rest_and_surfaces_the_error(monkeypatch, configured):
    store = fake_db(monkeypatch, {})

    async def failing_replace(session, key, provinces, synced_at):
        raise OSError("库连不上")

    monkeypatch.setattr(stat_sync.stat_tables, "replace_day", failing_replace)
    monkeypatch.setattr(stat_sync, "query_day", lambda key: [])
    with pytest.raises(OSError, match="库连不上"):
        await stat_sync.run(None)
    assert store["commits"] == 0


def test_nul_bytes_in_source_province_are_dropped():
    """PostgreSQL 不收 \x00：源库省份里带一个，这一天每晚都写库失败、后面排队的天一起被取消。"""

    rows = [{"province": "北京\x00", "total": 1, "processed": 0}, {"province": "北京", "total": 2, "processed": 1}]
    assert stat_sync.province_rows(rows) == [("北京", 3, 1)]
