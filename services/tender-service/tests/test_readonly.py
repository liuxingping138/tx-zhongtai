from contextlib import contextmanager
from datetime import date, datetime
from unittest.mock import MagicMock

import pymysql
import pytest
from fastapi.testclient import TestClient
from platform_common.actors import Actor
from platform_common.errors import DependencyUnavailableError, NotFoundError
from platform_common.route_audit import audit_routes, iter_api_routes, permission_map
from pydantic import ValidationError

from app.application import counts
from app.application import records as service
from app.application import statistics as stats
from app.core import audit, source
from app.core.config import Settings
from app.domain.fields import TABLES, columns
from app.domain.queries import ListQuery, StatsQuery
from app.main import app
from app.repositories import records, statistics


class Reader:
    def __init__(self, results):
        self.results = iter(results)
        self.calls = []

    def select(self, sql, params=()):
        self.calls.append((sql, params))
        assert sql.startswith("SELECT ")
        return next(self.results)


@pytest.mark.parametrize("kind,status", TABLES)
def test_status_routes_to_one_table_and_never_reads_content(kind, status):
    reader = Reader([[{"id": 123}]])
    rows = records.list_records(reader, kind, ListQuery(project_status=status, page=2))
    assert rows == [{"id": 123}]
    for sql, params in reader.calls:
        assert TABLES[kind, status] in sql
        if status in ("0", "1"):
            assert "project_status = %s" in sql and params[0] == status
        else:
            assert "WHERE 1=1" in sql
        if status == "1":
            assert "ORDER BY public_date DESC, purchaser_provname DESC, id DESC" in sql
        else:
            assert "ORDER BY public_date DESC, id DESC" in sql
        assert " content" not in sql and " JOIN " not in sql
    expected_limit = (21, 20)
    assert reader.calls[0][1][-2:] == expected_limit


def test_order_clause_with_scope_orders_by_province():
    reader = Reader([[{"id": 123}]])
    records.list_records(reader, "purchaser", ListQuery(project_status="0", purchaser_provname=["广东"]))
    assert "ORDER BY public_date DESC, purchaser_provname DESC, id DESC" in reader.calls[0][0]


def test_filters_escape_keywords_bind_values_and_include_end_day():
    query = ListQuery(
        project_name="%' OR 1=1_",
        purchaser_provname=["北京", "河北"],
        purchaser_cityname=["北京市"],
        purchaser_countyname=["朝阳区"],
        project_content_id="123",
        is_supp_scene=["0"],
        collect_date_from="2026-11-01",
        collect_date_to="2026-11-12",
        public_date_to="2026-11-12",
        create_time_from="2026-11-01",
    )
    sql, params = records.where_clause(query)
    assert "OR 1=1" not in sql
    assert "%=%' OR 1==1=_%" in params
    assert "2026-11-13" in params
    assert "purchaser_provname IN (%s, %s)" in sql
    assert "create_time >= %s" in sql


@pytest.mark.parametrize(
    "values",
    [
        {"project_status": "2"},
        {"page": 0},
        {"page_size": 101},
        {"unknown": "value"},
        {"collect_date_from": "2026-11-12", "collect_date_to": "2026-11-01"},
        {"public_date_to": "9999-12-31"},
        {"is_supp_scene": ["2"]},
        {"project_name": "智慧城市"},
        {"project_name": "智慧城市", "collect_date_from": "2026-11-01"},
        {"project_name": "智慧城市", "collect_date_from": "2025-01-01", "collect_date_to": "2026-11-12"},
    ],
)
def test_invalid_filters_rejected(values):
    with pytest.raises(ValidationError):
        ListQuery(**values)


@pytest.mark.parametrize(
    "date_kwargs",
    [
        {"collect_date_from": "2026-11-01", "collect_date_to": "2026-11-12"},
        {"public_date_from": "2026-11-01", "public_date_to": "2026-11-12"},
        {"create_time_from": "2026-11-01", "create_time_to": "2026-11-12"},
    ],
)
def test_project_name_allows_bounded_date_ranges(date_kwargs):
    query = ListQuery(project_name="智慧城市", **date_kwargs)
    assert query.project_name == "智慧城市"


def test_content_uses_confirmed_uid_and_exact_original_collect_date():
    reader = Reader([[{"html": "<p>原文</p>"}]])
    result = records.read_content(reader, {"project_content_id": "a" * 32, "collect_date": "2026-11-12"})
    assert result["html"] == "<p>原文</p>"
    sql, params = reader.calls[0]
    assert "crawler2021.zhaobiao2021_prod" in sql
    assert "uid = %s AND create_time = %s" in sql
    assert params == ("a" * 32, "2026-11-12")


def test_short_numeric_id_only_reads_qlm():
    reader = Reader([[{"html": "<table>正文</table>"}]])
    records.read_content(reader, {"project_content_id": "1234567890123"})
    assert "infocontent AS html" in reader.calls[0][0]
    assert "qlm_saas_content" in reader.calls[0][0]
    assert reader.calls[0][1] == (1234567890123,)


@pytest.mark.parametrize("reference", [{}, {"project_content_id": "12abc"}, {"project_content_id": "a" * 32}])
def test_missing_reference_does_not_scan_body_tables(reference):
    reader = Reader([])
    assert records.read_content(reader, reference) is None
    assert not reader.calls


def bind_reader(monkeypatch, target, reader):
    @contextmanager
    def fake_reader(**kwargs):
        yield reader

    monkeypatch.setattr(target, "source_reader", fake_reader)


def test_delivered_content_resolves_collect_date_from_original(monkeypatch):
    reader = Reader(
        [
            [{"id": 20, "project_content_id": "a" * 32, "collect_date": "wrong"}],
            [{"project_content_id": "a" * 32, "collect_date": "2026-11-12"}],
            [{"html": "<p>正文</p>"}],
        ]
    )
    bind_reader(monkeypatch, service, reader)
    assert service.get_content("winbid", "1", 20)["html"] == "<p>正文</p>"
    assert TABLES["winbid", "1"] in reader.calls[0][0]
    assert TABLES["winbid", "0"] in reader.calls[1][0]
    assert reader.calls[2][1][1] == "2026-11-12"


def test_bigint_ids_are_strings_and_dates_are_preserved(monkeypatch):
    reader = Reader(
        [
            [{"id": 2005511121291911170, "create_time": datetime(2026, 11, 12, 8), "collect_date": date(2026, 11, 12)}],
        ]
    )
    bind_reader(monkeypatch, service, reader)
    result = service.list_records("winbid", ListQuery())
    assert result["items"][0]["id"] == "2005511121291911170"
    assert result["items"][0]["create_time"] == "2026-11-12 08:00:00"
    assert result["items"][0]["collect_date"] == "2026-11-12"


def test_missing_record_and_body_return_404(monkeypatch):
    for fn, results in [
        (service.get_record, [[], [], []]),
        (service.get_content, [[], [], []]),
        (service.get_content, [[{"id": 1, "project_content_id": ""}]]),
    ]:
        bind_reader(monkeypatch, service, Reader(results))
        with pytest.raises(NotFoundError):
            fn("winbid", "0", 1)


def test_fallback_finds_record_in_alternate_status(monkeypatch):
    # 当按 0 查不到时，自动在 1 查到并返回
    reader = Reader([[], [{"id": 1001, "project_name": "项目交付", "project_status": "1"}]])
    bind_reader(monkeypatch, service, reader)
    row = service.get_record("winbid", "0", 1001)
    assert row["id"] == "1001"
    assert row["project_status"] == "1"


def test_raw_row_with_status_one_is_found_without_the_status_filter(monkeypatch):
    # 「全部」视图里的状态 1 行（原始表主键）：交付表、原始表按状态都对不上，最后不限状态查原始表找到它
    raw = {"id": 2002, "project_name": "原始表里通过的", "project_status": "1"}
    reader = Reader([[], [], [raw]])
    bind_reader(monkeypatch, service, reader)
    row = service.get_record("winbid", "1", 2002)
    assert row["id"] == "2002"
    last_sql, last_params = reader.calls[-1]
    assert "bid_winbid_info_dis_pro " in last_sql and "project_status" not in last_sql.split("WHERE")[1]
    assert last_params == (2002,)


def test_content_id_with_spaces_still_reads_the_content():
    reader = Reader([[{"html": "<p>正文</p>"}]])
    assert records.read_content(reader, {"project_content_id": " 12345 "}) == {"html": "<p>正文</p>"}
    assert reader.calls[0][1] == (12345,)


def test_raw_row_content_reuses_its_own_collect_date_without_extra_lookup(monkeypatch):
    # 「全部」视图（all）直接读原始表，已带有 collect_date，即使该行 project_status='1' 也不重复反查原始表
    raw = {"id": 2002, "project_content_id": "a" * 32, "collect_date": "2026-11-12", "project_status": "1"}
    reader = Reader([[raw], [{"html": "<p>原始表正文</p>"}]])
    bind_reader(monkeypatch, service, reader)
    body, effective = service._resolve_content_and_status("winbid", "all", 2002)
    assert body == {"html": "<p>原始表正文</p>"} and effective == "1"
    assert len(reader.calls) == 2 and "zhaobiao2021_prod" in reader.calls[1][0]


def test_workflow_counts_equal_without_double_counting_source(monkeypatch):
    reader = Reader(
        [
            [{"province": "北京", "total": 10, "processed": 3}],
            [{"province": "北京", "total": 5, "processed": 2}],
            [],
            [],
        ]
    )
    bind_reader(monkeypatch, stats, reader)
    stats._cache.clear()
    query = StatsQuery(date_from="2026-11-11", date_to="2026-11-12")
    result = stats.get_statistics(query)
    assert result["daily"][0] == {
        "date": "2026-11-11",
        "purchaser": 10,
        "winbid": 5,
        "tagged": 5,
        "enriched": 5,
        "scenario": 0,
    }
    assert result["daily"][1]["purchaser"] == result["daily"][1]["tagged"] == 0
    assert result["provinces"][0]["tagged"] == 5
    assert result["provinces"][0]["purchaser_passed"] == 3
    assert result["provinces"][0]["winbid_passed"] == 2
    assert stats.get_statistics(query) is result
    assert len(reader.calls) == 4
    assert all("approval" not in sql for sql, _ in reader.calls)


def test_totals_only_count_raw_tables_and_cache(monkeypatch):
    reader = Reader([[{"total": 10}], [{"total": 2}], [{"total": 20}], [{"total": 3}]])
    bind_reader(monkeypatch, counts, reader)
    result = counts._totals()
    assert result["total"] == 30
    assert result["purchaser"] == 10
    assert result["purchaser_passed"] == 2
    assert result["winbid"] == 20
    assert result["winbid_passed"] == 3
    assert len(reader.calls) == 4
    assert all(sql.startswith("SELECT COUNT(*) AS total FROM bid_") for sql, _ in reader.calls)


def test_filter_count_uses_same_where_as_list():
    reader = Reader([[{"total": 7}]])
    query = ListQuery(project_status="1", purchaser_provname=["北京"])
    assert records.count_records(reader, "winbid", query) == 7
    where, params = records.where_clause(query)
    assert where in reader.calls[0][0]
    assert reader.calls[0][1] == params


def test_daily_uses_collect_date_and_status_one():
    reader = Reader([[]])
    statistics.daily(reader, "winbid", date(2026, 11, 12))
    sql, params = reader.calls[0]
    assert "project_status = '1'" in sql
    assert params == ("2026-11-12",)


@pytest.mark.parametrize("dates", [("2026-11-12", "2026-11-01"), ("2026-10-01", "2026-11-12")])
def test_stats_range_is_bounded(dates):
    with pytest.raises(ValidationError):
        StatsQuery(date_from=dates[0], date_to=dates[1])


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE x SET y=1",
        "DELETE FROM x",
        "INSERT INTO x VALUES (1)",
        "ALTER TABLE x ADD y INT",
        "DROP TABLE x",
        "SELECT 1; DELETE FROM x",
    ],
)
def test_reader_rejects_writes_before_cursor_is_opened(sql):
    connection = MagicMock()
    with pytest.raises(ValueError):
        source.Reader(connection).select(sql)
    connection.cursor.assert_not_called()


def test_reader_binds_and_returns_to_pool_without_committing(monkeypatch):
    source.clear_pool()
    settings = Settings(mysql_host="example.invalid")
    monkeypatch.setattr(source, "get_settings", lambda: settings)
    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value.fetchall.return_value = [{"ready": 1}]
    connect = MagicMock(return_value=connection)
    monkeypatch.setattr(source.pymysql, "connect", connect)
    assert source._ready()
    connection.commit.assert_not_called()
    assert connect.call_args.kwargs["autocommit"] is True
    assert source._ready()
    assert connect.call_count == 1
    source.clear_pool()
    connection.close.assert_called_once()


def test_source_unavailable_is_503(monkeypatch):
    source.clear_pool()
    monkeypatch.setattr(source, "get_settings", Settings)
    with pytest.raises(DependencyUnavailableError), source.source_reader():
        pass
    monkeypatch.setattr(source, "get_settings", lambda: Settings(mysql_host="example.invalid"))
    monkeypatch.setattr(source.pymysql, "connect", MagicMock(side_effect=pymysql.OperationalError(2003, "failed")))
    with pytest.raises(DependencyUnavailableError), source.source_reader():
        pass


def test_only_get_routes_and_resource_authorization():
    assert audit_routes(app) == []
    mapping = permission_map(app)
    assert len(mapping) == 12
    for route in iter_api_routes(app):
        if route.path.startswith("/api/"):
            assert route.methods == {"GET"}
    assert mapping["GET /api/v1/tender/purchaser/export"][:2] == ("tender.purchaser", "export")
    assert mapping["GET /api/v1/tender/winbid/export"][:2] == ("tender.winbid", "export")
    assert mapping["GET /api/v1/tender/winbid/{record_id}/content"][:2] == ("tender.winbid", "read")


def test_http_requires_authentication_and_refuses_mutations():
    with TestClient(app) as client:
        assert client.get("/api/v1/tender/winbid").status_code == 401
        assert client.post("/api/v1/tender/winbid", json={}).status_code == 405
        assert client.get("/health/live").status_code == 200


def test_production_rejects_unset_and_demo_secret():
    for secret in ["", "dev-only-secret"]:
        with pytest.raises(ValidationError):
            Settings(environment="production", iam_service_secret=secret)


def test_columns_match_business_types():
    assert "winbid" in columns("winbid") and "open_date" not in columns("winbid")
    assert "open_date" in columns("purchaser") and "winbid" not in columns("purchaser")
    assert "content" not in columns("purchaser")


def test_background_count_deduplicates_and_returns_ready(monkeypatch):
    from concurrent.futures import Future

    future = Future()
    executor = MagicMock()
    executor.submit.return_value = future
    monkeypatch.setattr(counts, "_executor", executor)
    counts._jobs.clear()

    def operation():
        return {"total": 9}

    assert counts.poll("key", operation)["state"] == "pending"
    assert counts.poll("key", operation)["state"] == "pending"
    executor.submit.assert_called_once()
    future.set_result({"state": "ready", "data": {"total": 9}, "message": ""})
    assert counts.poll("key", operation)["data"]["total"] == 9
    counts._jobs.clear()


def test_count_failures_are_terminal():
    def fail():
        raise DependencyUnavailableError()

    assert counts._run(fail)["state"] == "error"


def test_list_reads_one_extra_row_to_determine_next_page(monkeypatch):
    reader = Reader([[{"id": i} for i in range(21)]])
    bind_reader(monkeypatch, service, reader)
    result = service.list_records("winbid", ListQuery())
    assert len(result["items"]) == 20
    assert result["has_more"] is True
    assert len(reader.calls) == 1


def test_http_routes_validate_filters_and_return_envelopes(monkeypatch):
    # 逐条替换已标记的权限依赖，不接触真实 IAM。

    for route in iter_api_routes(app):
        if route.path.startswith("/api/"):
            for dependency in route.dependencies:
                app.dependency_overrides[dependency.dependency] = lambda: None
            # 查看正文、导出要拿操作人写审计，权限依赖挂在参数上
            for sub in route.dependant.dependencies:
                if sub.call is not None:
                    app.dependency_overrides[sub.call] = lambda: Actor(id="u1", name="测试")
    monkeypatch.setattr(
        service, "list_records", lambda kind, query: {"items": [], "has_more": False, "page": query.page}
    )
    monkeypatch.setattr(service, "get_record", lambda *args: {"id": "123"})
    monkeypatch.setattr(service, "get_content", lambda *args: {"html": "<p>正文</p>"})
    audited: list[dict[str, object]] = []

    async def fake_audit(**kwargs: object) -> None:
        audited.append(kwargs)

    monkeypatch.setattr(service, "emit_content_audit", fake_audit)
    monkeypatch.setattr(counts, "get_count", lambda *args: {"state": "ready", "data": {"total": 3}})
    monkeypatch.setattr(counts, "get_totals", lambda: {"state": "pending", "data": None})
    monkeypatch.setattr(stats, "get_statistics", lambda query: {"daily": []})
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/tender/purchaser?project_status=2").status_code == 422
            assert client.get("/api/v1/tender/purchaser?unknown=x").status_code == 422
            assert client.get("/api/v1/tender/purchaser?collect_date_from=bad").status_code == 422
            for path in [
                "/purchaser",
                "/winbid/123",
                "/winbid/123/content",
                "/winbid/count",
                "/statistics/totals",
                "/statistics?date_from=2026-11-12&date_to=2026-11-12",
            ]:
                response = client.get("/api/v1/tender" + path)
                assert response.status_code == 200, response.text
                assert response.json()["code"] == "OK"
            actor = Actor(id="u1", name="测试")
            assert audited == [{"actor": actor, "kind": "winbid", "record_id": 123, "project_status": "1"}]
    finally:
        app.dependency_overrides.clear()


def test_collect_date_range_routes_as_daily_values_not_cross_shard_range():
    sql, params = records.where_clause(
        ListQuery(project_status="1", collect_date_from="2026-11-10", collect_date_to="2026-11-12")
    )
    assert "collect_date IN (%s, %s, %s)" in sql
    assert params == ("1", "2026-11-10", "2026-11-11", "2026-11-12")
    sql, params = records.where_clause(
        ListQuery(project_status="1", collect_date_from="2026-11-12", collect_date_to="2026-11-12")
    )
    assert "collect_date = %s" in sql
    assert params == ("1", "2026-11-12")


def test_totals_keep_last_success_while_refreshing_or_failed(monkeypatch):
    snapshot = {"total": 42, "purchaser": 20, "winbid": 22, "as_of": "2026-11-12T13:00:00+08:00"}
    monkeypatch.setattr(counts, "_last_totals", None)
    result = {"state": "ready", "data": snapshot}
    monkeypatch.setattr(counts, "poll", lambda *args: result)
    assert counts.get_totals()["data"] == snapshot
    result = {"state": "pending", "data": None}
    assert counts.get_totals() == {"state": "pending", "data": snapshot}
    result = {"state": "error", "data": None, "message": "源库超时"}
    assert counts.get_totals()["data"] == snapshot
    assert counts.get_totals()["message"] == "源库超时"


def test_empty_source_body_reports_matched_but_empty(monkeypatch):
    reader = Reader([[{"id": 1, "project_content_id": "a" * 32, "collect_date": "2023-08-03"}], [{"html": ""}]])
    bind_reader(monkeypatch, service, reader)
    with pytest.raises(NotFoundError, match="已关联到源记录，但正文内容为空"):
        service.get_content("purchaser", "0", 1)


async def test_totals_warmup_submits_before_first_page_visit(monkeypatch):
    import asyncio

    from app import main

    called = []
    warmed_counts = []
    monkeypatch.setattr(main, "get_totals", lambda: called.append(True))
    monkeypatch.setattr(main, "get_count", lambda kind, q: warmed_counts.append((kind, q.project_status)))

    async def stop_after_first(interval):
        assert interval == 60
        raise asyncio.CancelledError()

    monkeypatch.setattr(main.asyncio, "sleep", stop_after_first)
    with pytest.raises(asyncio.CancelledError):
        await main.warm_totals()
    assert called == [True]
    assert ("purchaser", "0") in warmed_counts
    assert ("winbid", "0") in warmed_counts


def test_baseline_count_keeps_snapshot_while_refreshing(monkeypatch):
    monkeypatch.setattr(counts, "_baseline_counts", {("purchaser", "0"): 123456})
    monkeypatch.setattr(counts, "poll", lambda *args: {"state": "pending", "data": None, "message": "正在统计"})
    res = counts.get_count("purchaser", ListQuery(project_status="0"))
    assert res["state"] == "ready"
    assert res["data"] == {"total": 123456}

    # 没有快照且有筛选时正常返回 poll 结果
    res_filtered = counts.get_count("purchaser", ListQuery(purchaser_provname=["广东"]))
    assert res_filtered["state"] == "pending"


def test_counts_count_executes_and_saves_baseline(monkeypatch):
    reader = Reader([[{"total": 888}]])
    monkeypatch.setattr(counts, "source_reader", lambda **kwargs: contextmanager(lambda: (yield reader))())
    res = counts._count("purchaser", ListQuery(project_status="0"))
    assert res == {"total": 888}
    assert counts._baseline_counts[("purchaser", "0")] == 888

    reader2 = Reader([[{"total": 66}]])
    monkeypatch.setattr(counts, "source_reader", lambda **kwargs: contextmanager(lambda: (yield reader2))())
    res2 = counts._count("purchaser", ListQuery(project_status="1", purchaser_provname=["广东"]))
    assert res2 == {"total": 66}


async def test_export_records_writes_xlsx_without_content_and_enforces_limit(monkeypatch):
    from io import BytesIO

    from openpyxl import load_workbook
    from platform_common.errors import ApiError

    sample = {
        "id": 1001,
        "project_content_id": "abc123",
        "project_name": "测试招标项目",
        "project_code": "ZB-001",
        "purchaser_provname": "广东省",
        "purchaser_cityname": "深圳市",
        "purchaser_countyname": "南山区",
        "purchaser": "测试单位",
        "purchaser_address": "测试地址",
        "agency": "测试代理",
        "public_date": "2026-11-12",
        "from_url": "https://example.com",
        "first_indty_name": "数字政府",
        "second_indty_name": "",
        "third_indty_name": "",
        "first_scene_name": "",
        "second_scene_name": "",
        "third_scene_name": "",
        "project_status": "1",
        "is_supp_scene": 1,
        "collect_date": "2026-11-12",
        "create_time": "2026-11-12 10:00:00",
        "budget_fund": "123.45",
        "open_date": "2026-11-20",
        "end_date": "2026-11-25",
    }
    reader = Reader([[sample]])
    bind_reader(monkeypatch, service, reader)
    payload = await service.export_records("purchaser", ListQuery(project_status="1"))
    book = load_workbook(BytesIO(payload))
    sheet = book.active
    assert sheet is not None
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][0] == "项目名称"
    assert "预算金额（万元）" in rows[0]
    assert "正文" not in rows[0]
    assert rows[1][0] == "测试招标项目"
    assert "通过" in rows[1]
    assert "已补充" in rows[1]

    raw_sample = {**sample, "project_status": "0", "is_supp_scene": 0}
    bind_reader(monkeypatch, service, Reader([[raw_sample]]))
    raw_payload = await service.export_records("purchaser", ListQuery(project_status="0"))
    raw_rows = list(load_workbook(BytesIO(raw_payload)).active.iter_rows(values_only=True))  # type: ignore[union-attr]
    assert "未通过" in raw_rows[1]
    assert "未补充" in raw_rows[1]

    monkeypatch.setattr(service.get_settings(), "export_max_rows", 1)
    too_many = Reader([[sample, {**sample, "id": 1002}]])
    bind_reader(monkeypatch, service, too_many)
    with pytest.raises(ApiError, match="超过单次导出上限"):
        await service.export_records("purchaser", ListQuery())


def test_statistics_concurrent_distinct_ranges_do_not_503_and_same_key_coalesces(monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    stats._cache.clear()
    started_a, gate_a = Event(), Event()
    calls: list[str] = []

    def fake_aggregate(query: StatsQuery) -> dict[str, object]:
        calls.append(f"{query.date_from}:{query.date_to}")
        if query.date_from.isoformat() == "2026-11-01":
            started_a.set()
            assert gate_a.wait(timeout=3)
        return {
            "daily": [],
            "provinces": [],
            "date_from": query.date_from.isoformat(),
            "date_to": query.date_to.isoformat(),
            "as_of": "now",
        }

    monkeypatch.setattr(stats, "_aggregate", fake_aggregate)
    q_a = StatsQuery(date_from="2026-11-01", date_to="2026-11-01")
    q_b = StatsQuery(date_from="2026-11-02", date_to="2026-11-02")
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_a1 = pool.submit(stats.get_statistics, q_a)
        assert started_a.wait(timeout=2)
        # 另一个不同日期区间不会被第一个查询锁死报错 503；同区间并发请求会合并等待同一结果。
        res_b = pool.submit(stats.get_statistics, q_b).result(timeout=2)
        f_a2 = pool.submit(stats.get_statistics, q_a)
        gate_a.set()
        res_a1 = f_a1.result(timeout=3)
        res_a2 = f_a2.result(timeout=3)
    assert res_b["date_from"] == "2026-11-02"
    assert res_a1 is res_a2
    assert calls.count("2026-11-01:2026-11-01") == 1

    # 领导请求报错时等待方同样收到该错误，且不会锁死后续重试；并发配额满时回 503。
    monkeypatch.setattr(stats, "_aggregate", lambda _q: (_ for _ in ()).throw(DependencyUnavailableError("源库忙")))
    with pytest.raises(DependencyUnavailableError, match="源库忙"):
        stats.get_statistics(StatsQuery(date_from="2026-11-03", date_to="2026-11-03"))
    monkeypatch.setattr(stats._COMPUTE_SEM, "acquire", lambda **_kw: False)
    with pytest.raises(DependencyUnavailableError, match="查询较多"):
        stats.get_statistics(StatsQuery(date_from="2026-11-04", date_to="2026-11-04"))


async def test_forbidden_sql_and_source_pool(monkeypatch) -> None:
    fake_conn = MagicMock()
    reader = source.Reader(fake_conn)
    for bad_sql in ("SELECT * FROM t FOR UPDATE", "SELECT * FROM t INTO OUTFILE '/tmp/x'"):
        with pytest.raises(ValueError, match="只读 SELECT"):
            reader.select(bad_sql)

    pooled = MagicMock()
    pooled_cur = MagicMock()
    pooled.cursor.return_value.__enter__.return_value = pooled_cur
    pooled.cursor.return_value.__exit__.return_value = False
    monkeypatch.setattr(source.pymysql, "connect", MagicMock(return_value=pooled))
    monkeypatch.setattr(
        source,
        "get_settings",
        lambda: Settings(mysql_host="127.0.0.1", mysql_port=3306, mysql_user="ro", mysql_password="pw"),
    )
    source.clear_pool()
    with source.source_reader() as r1:
        assert r1 is not None
    with source.source_reader() as r2:
        assert r2 is not None
    assert source.pymysql.connect.call_count == 1
    assert pooled.ping.call_count == 1
    pooled.ping.assert_called_with(reconnect=False)
    source.clear_pool()

    dead_conn = MagicMock()
    dead_conn.ping.side_effect = pymysql.OperationalError(2006, "gone")
    fresh_conn = MagicMock()
    fresh_cur = MagicMock()
    fresh_conn.cursor.return_value.__enter__.return_value = fresh_cur
    fresh_conn.cursor.return_value.__exit__.return_value = False
    monkeypatch.setattr(source.pymysql, "connect", MagicMock(return_value=fresh_conn))
    source._bucket(("127.0.0.1", 3306, "ro", 20)).put_nowait(dead_conn)
    with source.source_reader():
        pass
    dead_conn.close.assert_called_once()
    # 换上的新连接重新设成只读，不靠驱动重连（重连的会话丢了只读设置）
    fresh_cur.execute.assert_any_call("SET SESSION TRANSACTION READ ONLY")
    # 业务异常（如 NotFoundError）不污染健康连接，连接归还池中
    with pytest.raises(NotFoundError, match="missing"), source.source_reader():
        raise NotFoundError("missing")
    fresh_conn.close.assert_not_called()
    # 网络/驱动异常（OSError / MySQLError）才会标记连接损坏并关闭，且统一转为 503
    with pytest.raises(DependencyUnavailableError), source.source_reader():
        raise OSError("socket reset")
    fresh_conn.close.assert_called_once()
    source.clear_pool()


async def test_export_audit_reporting(monkeypatch) -> None:
    import httpx
    from platform_common.actors import Actor
    from platform_common.config import Environment

    await audit.close_audit_client()
    monkeypatch.setattr(
        audit,
        "get_settings",
        lambda: Settings.model_construct(
            environment=Environment.PRODUCTION, iam_service_secret="real-secret-token", audit_ingest_secret=""
        ),
    )
    with pytest.raises(DependencyUnavailableError, match="审计配置缺失"):
        await audit.emit_export_audit(actor=Actor(id="u1", name="张"), kind="purchaser", exported_rows=1, filters={})

    sent: list[dict[str, object]] = []
    created = 0
    closed = 0

    class _Client:
        is_closed = False

        def __init__(self, **_kw):
            nonlocal created
            created += 1

        async def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            sent.append({"url": url, "json": json, "headers": headers})
            return httpx.Response(200)

        async def aclose(self) -> None:
            nonlocal closed
            self.is_closed = True
            closed += 1

    monkeypatch.setattr(audit.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(
        audit,
        "get_settings",
        lambda: Settings(
            environment=Environment.PRODUCTION,
            iam_service_secret="real-secret-token",
            audit_ingest_secret="real-audit-token",
        ),
    )
    await audit.emit_export_audit(actor=Actor(id="u1", name="张"), kind="winbid", exported_rows=3, filters={"page": 1})
    await audit.emit_export_audit(actor=Actor(id="u1", name="张"), kind="winbid", exported_rows=2, filters={"page": 2})
    assert created == 1
    assert len(sent) == 2 and sent[0]["json"]["module_code"] == "tender.winbid"  # type: ignore[index]
    await audit.close_audit_client()
    assert closed == 1

    class _BadClient(_Client):
        async def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            return httpx.Response(503)

    monkeypatch.setattr(audit.httpx, "AsyncClient", _BadClient)
    with pytest.raises(DependencyUnavailableError, match="审计服务暂不可用"):
        await audit.emit_export_audit(actor=Actor(id="u1", name="张"), kind="winbid", exported_rows=3, filters={})
    await audit.close_audit_client()

    class _ErrClient(_Client):
        async def post(self, url: str, json: dict[str, object], headers: dict[str, str]):
            raise httpx.ConnectError("refused")

    monkeypatch.setattr(audit.httpx, "AsyncClient", _ErrClient)
    with pytest.raises(DependencyUnavailableError, match="审计服务暂不可用"):
        await audit.emit_export_audit(actor=Actor(id="u1", name="张"), kind="winbid", exported_rows=3, filters={})
    await audit.close_audit_client()


def test_content_is_withheld_when_the_audit_cannot_be_written(monkeypatch):
    # 正文和导出一样：审计写不进去就回 503，不放出没留痕的标书正文。
    for route in iter_api_routes(app):
        for sub in route.dependant.dependencies:
            if sub.call is not None:
                app.dependency_overrides[sub.call] = lambda: Actor(id="u1", name="测试")
    monkeypatch.setattr(service, "get_content", lambda *args: {"html": "<p>正文</p>"})

    async def audit_down(**_kwargs):
        raise DependencyUnavailableError("审计服务暂不可用，正文暂不能查看")

    monkeypatch.setattr(service, "emit_content_audit", audit_down)
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/tender/purchaser/9/content")
        assert response.status_code == 503
        assert "<p>" not in response.text
    finally:
        app.dependency_overrides.clear()


async def test_content_audit_names_the_record(monkeypatch):
    sent = {}

    class Client:
        is_closed = False

        def __init__(self, **_kwargs):
            pass

        async def post(self, url, json, headers):
            sent.update(json)
            return MagicMock(is_success=True)

        async def aclose(self) -> None:
            self.is_closed = True

    from app.core import audit

    await audit.close_audit_client()
    monkeypatch.setattr(audit, "get_settings", lambda: Settings(audit_ingest_secret="s" * 32))
    monkeypatch.setattr(audit.httpx, "AsyncClient", Client)
    await audit.emit_content_audit(actor=Actor(id="u1", name="测试"), kind="winbid", record_id=42, project_status="0")
    await audit.close_audit_client()
    assert sent["module_code"] == "tender.winbid"
    assert sent["action_code"] == "read"
    assert sent["target_id"] == "42"


async def test_view_content_records_resolved_project_status_on_fallback_and_all(monkeypatch):
    recorded: list[str] = []

    async def capture_audit(*, project_status: str, **_kwargs):
        recorded.append(project_status)

    monkeypatch.setattr(service, "emit_content_audit", capture_audit)
    # 请求 status="0" 未命中，回退到 status="1"（交付表）命中后，审计必须记真实状态 "1"
    fallback_reader = Reader(
        [
            [],
            [{"id": 20, "project_content_id": "a" * 32, "collect_date": "wrong", "project_status": "1"}],
            [{"project_content_id": "a" * 32, "collect_date": "2026-11-12"}],
            [{"html": "<p>回退正文</p>"}],
        ]
    )
    bind_reader(monkeypatch, service, fallback_reader)
    body = await service.view_content("winbid", "0", 20, actor=Actor(id="u1", name="测试"))
    assert body == {"html": "<p>回退正文</p>"}

    # 请求 status="all" 在原始表里读到 project_status="1" 的记录：已有原始表 collect_date，直接查正文并记状态 "1"
    all_reader = Reader(
        [
            [{"id": 21, "project_content_id": "b" * 32, "collect_date": "2026-11-10", "project_status": "1"}],
            [{"html": "<p>总表交付正文</p>"}],
        ]
    )
    bind_reader(monkeypatch, service, all_reader)
    body_all = await service.view_content("winbid", "all", 21, actor=Actor(id="u1", name="测试"))
    assert body_all == {"html": "<p>总表交付正文</p>"}
    assert len(all_reader.calls) == 2
    assert recorded == ["1", "1"]


def test_poll_measures_error_and_ready_ttl_from_completion_time(monkeypatch):
    from concurrent.futures import Future

    now = [0.0]
    monkeypatch.setattr(counts, "monotonic", lambda: now[0])
    counts._jobs.clear()
    futures = [Future(), Future()]
    submits = iter(futures)
    executor = MagicMock()
    executor.submit.side_effect = lambda *_args: next(submits)
    monkeypatch.setattr(counts, "_executor", executor)

    # t=0 提交，t=10 才失败：错误 TTL 3s 必须从完成时间 t=10 起算，而非提交时间 t=0
    assert counts.poll("err-key", lambda: {"total": 1})["state"] == "pending"
    now[0] = 10.0
    futures[0].set_result({"state": "error", "data": None, "message": "超时"})
    now[0] = 11.5
    res = counts.poll("err-key", lambda: {"total": 1})
    assert res["state"] == "error"
    assert executor.submit.call_count == 1
    # 超过完成时间 3s（t=13.5）后才允许重试
    now[0] = 13.5
    assert counts.poll("err-key", lambda: {"total": 1})["state"] == "pending"
    assert executor.submit.call_count == 2
    counts._jobs.clear()


def test_baseline_jobs_do_not_starve_user_counts_and_normalize_all_status(monkeypatch):
    from concurrent.futures import Future

    counts._jobs.clear()
    counts._baseline_counts.clear()
    monkeypatch.setattr(counts, "_last_totals", None)

    submitted_executors: list[str] = []

    def make_exec(name: str) -> MagicMock:
        ex = MagicMock()

        def _submit(*_args):
            submitted_executors.append(name)
            return Future()

        ex.submit.side_effect = _submit
        return ex

    monkeypatch.setattr(counts, "_totals_executor", make_exec("totals"))
    monkeypatch.setattr(counts, "_baseline_executor", make_exec("baseline"))
    monkeypatch.setattr(counts, "_executor", make_exec("user"))

    # 提交 7 个基准任务 + 2 个无条件 "" / "all" 归一化命中同一 key
    assert counts.get_totals()["state"] == "pending"
    for kind in ("purchaser", "winbid"):
        for status in ("", "all", "1", "0"):
            assert counts.get_count(kind, ListQuery(project_status=status))["state"] == "pending"
    assert submitted_executors.count("totals") == 1
    # "" 与 "all" 归一化到同一个 baseline:{kind}:all，只提交 6 个 baseline 任务
    assert submitted_executors.count("baseline") == 6

    # 基准任务不占用户配额：用户仍可提交满 _MAX_PENDING 个筛选计数任务
    for idx in range(counts._MAX_PENDING):
        res = counts.get_count("purchaser", ListQuery(project_status="1", purchaser_provname=[f"省{idx}"]))
        assert res["state"] == "pending"
    overflow = counts.get_count("purchaser", ListQuery(project_status="1", purchaser_provname=["超出"]))
    assert overflow["state"] == "error"
    assert "统计任务较多" in overflow["message"]
    counts._jobs.clear()


def test_totals_populates_last_totals_and_empty_content_id_skips_original_scan(monkeypatch):
    counts._baseline_counts.clear()
    monkeypatch.setattr(counts, "_last_totals", None)
    reader = Reader([[{"total": 15}], [{"total": 5}], [{"total": 25}], [{"total": 7}]])
    bind_reader(monkeypatch, counts, reader)
    snapshot = counts._totals()
    assert counts._last_totals == snapshot

    # status="1" 但 project_content_id 为空时，绝不扫描 2400 万原始表
    empty_id_reader = Reader([[{"id": 99, "project_status": "1", "project_content_id": ""}]])
    bind_reader(monkeypatch, service, empty_id_reader)
    with pytest.raises(NotFoundError, match="未在指定正文表中找到"):
        service.get_content("purchaser", "1", 99)
    assert len(empty_id_reader.calls) == 1
    assert records.original_reference(Reader([]), "purchaser", {"project_content_id": ""}) is None


async def test_warm_totals_survives_errors_and_lifespan_cleans_resources(monkeypatch):
    import asyncio

    from app import main

    attempts = 0
    warmed: list[tuple[str, str]] = []

    def flaky_totals():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("transient")

    monkeypatch.setattr(main, "get_totals", flaky_totals)
    monkeypatch.setattr(main, "get_count", lambda kind, q: warmed.append((kind, q.project_status)))

    sleeps = 0

    async def fake_sleep(interval):
        nonlocal sleeps
        assert interval == 60
        sleeps += 1
        if sleeps >= 2:
            raise asyncio.CancelledError()

    monkeypatch.setattr(main.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await main.warm_totals()
    assert attempts == 2
    assert ("purchaser", "all") in warmed
    assert ("winbid", "all") in warmed

    # lifespan 关闭时必须清理连接池、线程池和审计客户端
    cleared = []
    shut_down = []
    audit_closed = []
    monkeypatch.setattr(main, "clear_pool", lambda: cleared.append(True))
    monkeypatch.setattr(main, "shutdown_executors", lambda: shut_down.append(True))

    async def fake_close_audit():
        audit_closed.append(True)

    monkeypatch.setattr(main, "close_audit_client", fake_close_audit)
    with TestClient(app):
        pass
    assert cleared == [True]
    assert shut_down == [True]
    assert audit_closed == [True]


def test_source_reader_bounded_semaphore_rejects_when_saturated(monkeypatch):
    source.clear_pool()
    settings = Settings(mysql_host="127.0.0.1", mysql_connect_timeout=1)
    monkeypatch.setattr(source, "get_settings", lambda: settings)
    fake_sem = MagicMock()
    fake_sem.acquire.return_value = False
    monkeypatch.setattr(source, "_semaphore", lambda _key: fake_sem)
    with pytest.raises(DependencyUnavailableError, match="连接繁忙"), source.source_reader():
        pass
    fake_sem.release.assert_not_called()


def test_source_reader_turns_socket_oserror_into_503(monkeypatch):
    source.clear_pool()
    settings = Settings(mysql_host="127.0.0.1", mysql_connect_timeout=1)
    monkeypatch.setattr(source, "get_settings", lambda: settings)

    # 1. 建立连接时底层 socket 抛 OSError
    monkeypatch.setattr(pymysql, "connect", MagicMock(side_effect=OSError("network unreachable")))
    with pytest.raises(DependencyUnavailableError) as err, source.source_reader():
        pass
    assert err.value.http_status == 503

    # 2. 查询过程中底层 socket 抛 OSError：转 503 且关闭损坏连接
    conn = MagicMock()
    cursor = MagicMock()
    cursor.execute.side_effect = OSError("connection reset by peer")
    conn.cursor.return_value.__enter__.return_value = cursor
    monkeypatch.setattr(source, "_acquire_connection", lambda *_a, **_kw: conn)
    with pytest.raises(DependencyUnavailableError) as err2, source.source_reader() as reader:
        reader.select("SELECT 1")
    assert err2.value.http_status == 503
    conn.close.assert_called_once()
