"""智库统计中心单测：领域口径、应用汇总、多工作表 Excel 导出与路由鉴权。"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from platform_common.actors import Actor
from platform_common.errors import ApiError, NotFoundError, PermissionDeniedError
from platform_common.route_audit import iter_api_routes

from app.core.database import get_db_session
from app.favorites.domain.access import FavoritesAccess
from app.main import app
from app.statistics.api import routes as stats_routes
from app.statistics.application import export as export_svc
from app.statistics.application import statistics as stats_svc
from app.statistics.domain.specs import (
    DIMENSIONS_BY_SCOPE,
    DimensionSpec,
    StatisticsQuery,
    aggregate_classification_counts,
    compute_delta_pct,
    format_bucket_label,
    format_human_size,
    libraries_for_scope,
    parse_wan_amount,
    resolve_time_window,
)
from app.statistics.repositories import rankings
from app.statistics.repositories import statistics as repo


def _actor() -> Actor:
    return Actor(id="u-leader", name="管理领导")


def test_resolve_time_window_presets_and_custom() -> None:
    now = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)  # 北京时间 2026-11-27 17:00
    w7 = resolve_time_window(preset="7d", date_from=None, date_to=None, now_utc=now)
    assert w7.date_from == "2026-11-21"
    assert w7.date_to == "2026-11-27"
    assert w7.days == 7
    assert w7.prev_start_utc is not None

    wq = resolve_time_window(preset="quarter", date_from=None, date_to=None, now_utc=now)
    assert wq.date_from == "2026-10-01"
    assert wq.date_to == "2026-11-27"

    wy = resolve_time_window(preset="year", date_from=None, date_to=None, now_utc=now)
    assert wy.date_from == "2026-01-01"

    wall = resolve_time_window(preset="all", date_from=None, date_to=None, now_utc=now)
    assert wall.start_utc is None
    assert wall.prev_start_utc is None

    wcustom = resolve_time_window(
        preset="30d",
        date_from=date(2026, 11, 10),
        date_to=date(2026, 11, 1),
        now_utc=now,
    )
    assert wcustom.preset == "custom"
    assert wcustom.date_from == "2026-11-01"
    assert wcustom.date_to == "2026-11-10"
    assert wcustom.days == 10


def test_classification_pipe_split_and_helpers() -> None:
    spec = DimensionSpec("industry", "行业", pipe_split=True, exclude_values=frozenset({"无"}))
    rows = [("党政|中小", 10), ("无", 99), ("党政", 5), ("", 3), ("农业", 7)]
    agg = aggregate_classification_counts(rows, spec=spec)
    assert agg == [("党政", 15), ("中小", 10), ("农业", 7), ("未定义", 3)]

    assert parse_wan_amount("1,280.5万元") == 1280.5
    assert parse_wan_amount("待定") == 0.0
    assert parse_wan_amount(None) == 0.0

    assert compute_delta_pct(15, 10) == 50.0
    assert compute_delta_pct(5, 0) == 100.0
    assert compute_delta_pct(0, 0) == 0.0
    assert compute_delta_pct(10, None) is None

    bkt = datetime(2026, 11, 23, 0, 0)
    assert format_bucket_label(bkt, "day") == "11-23"
    assert format_bucket_label(bkt, "week").endswith("W48")
    assert format_bucket_label(bkt, "month") == "2026-11"
    assert format_bucket_label(bkt, "quarter") == "2026 Q4"
    assert format_bucket_label(bkt, "year") == "2026年"
    assert libraries_for_scope("all") == ("knowledge", "reports", "proposals")
    assert libraries_for_scope("reports") == ("reports",)
    assert len(DIMENSIONS_BY_SCOPE["proposals"]) >= 4
    assert format_human_size(0) == "0 B"
    assert format_human_size(512) == "512 B"
    assert format_human_size(24 * 1024 * 1024) == "24.00 MB"
    assert format_human_size(19 * 1024 * 1024 * 1024) == "19.00 GB"


def _stub_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    sample_doc = repo.RankedDocument(
        id=str(uuid.uuid4()),
        library="knowledge",
        title="智慧农业经分月报.pdf",
        category="经分",
        industry="农业",
        dept="政企事业部",
        file_suffix="pdf",
        file_size_bytes=1024 * 1024 * 5,
        uploader="马丽",
        uploaded_at=now,
        is_defined=True,
        downloads=12,
        previews=58,
        favorites=4,
    )
    monkeypatch.setattr(
        repo,
        "fetch_library_totals",
        AsyncMock(
            return_value={
                "knowledge": repo.LibraryAssetSummary("knowledge", 100, 95, 1024 * 1024 * 500),
                "reports": repo.LibraryAssetSummary("reports", 20, 18, 1024 * 1024 * 80),
                "proposals": repo.LibraryAssetSummary("proposals", 10, 9, 1024 * 1024 * 40),
            }
        ),
    )
    monkeypatch.setattr(
        repo,
        "fetch_behavior_summary",
        AsyncMock(
            side_effect=[
                repo.BehaviorSummary(
                    uploads=24, previews=300, downloads=36, favorites=10, unfavorites=2, governance=40, active_users=18
                ),
                repo.BehaviorSummary(
                    uploads=20, previews=240, downloads=30, favorites=8, unfavorites=1, governance=30, active_users=15
                ),
            ]
        ),
    )
    monkeypatch.setattr(
        repo,
        "fetch_dimension_raw_counts",
        AsyncMock(return_value=[("经分", 45), ("产品", 35), ("", 5)]),
    )
    monkeypatch.setattr(
        repo,
        "fetch_proposal_win_summary",
        AsyncMock(return_value=repo.ProposalWinSummary(10, 6, 2, 1, 1, 75.0, 1200.5)),
    )
    monkeypatch.setattr(
        repo,
        "fetch_trend_series",
        AsyncMock(
            return_value=[
                repo.TrendBucket("2026-11-16", "26 W47", 10, 4, 2, 18, 140, 16, 12),
                repo.TrendBucket("2026-11-23", "26 W48", 14, 6, 3, 22, 160, 20, 18),
            ]
        ),
    )
    monkeypatch.setattr(
        repo,
        "fetch_top_documents_by_metrics",
        AsyncMock(return_value={"download": [sample_doc], "preview": [sample_doc], "favorite": [sample_doc]}),
    )
    actor_row = repo.RankedActor("u-1", "马丽", 12, 20, 80, 15, 9)
    monkeypatch.setattr(repo, "fetch_top_actors", AsyncMock(return_value=([actor_row], [actor_row])))
    monkeypatch.setattr(
        repo,
        "fetch_top_departments",
        AsyncMock(return_value=[repo.RankedDepartment("政企事业部", 80, 76)]),
    )
    monkeypatch.setattr(
        repo,
        "fetch_document_peek",
        AsyncMock(
            return_value=repo.DocumentPeekData(
                doc=sample_doc,
                recent_logs=[repo.DocumentActivityItem("张晓宇", "下载", "", now)],
            )
        ),
    )


@pytest.mark.asyncio
async def test_overview_and_excel_export(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_repo(monkeypatch)
    fake_session = AsyncMock()
    overview = await stats_svc.get_statistics_overview(fake_session, query=StatisticsQuery())
    assert overview["assets"]["total_files"] == 130
    assert overview["assets"]["undefined_files"] == 8
    assert overview["behavior"]["uploads_delta_pct"] == 20.0
    assert overview["proposal_win"]["win_rate"] == 75.0
    assert len(overview["top_documents"]["download"]) == 1

    # 导出 5 张工作表 + 审计入队
    _stub_repo(monkeypatch)
    enqueue = AsyncMock()
    monkeypatch.setattr(export_svc, "enqueue_event", enqueue)
    xlsx = await export_svc.export_statistics_excel(fake_session, actor=_actor(), query=StatisticsQuery())
    wb = load_workbook(BytesIO(xlsx))
    assert wb.sheetnames == ["总览指标", "分类分布", "行为趋势", "热门文档", "贡献排行"]
    assert enqueue.await_count == 1
    assert enqueue.await_args.kwargs["event_type"] == "thinktank.statistics.exported"


@pytest.mark.asyncio
async def test_document_detail_found_and_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_repo(monkeypatch)
    fake_session = AsyncMock()
    res = await stats_svc.get_document_detail(fake_session, library="knowledge", file_id=uuid.uuid4())
    assert res["document"]["title"] == "智慧农业经分月报.pdf"
    assert len(res["recent_logs"]) == 1

    monkeypatch.setattr(repo, "fetch_document_peek", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError):
        await stats_svc.get_document_detail(fake_session, library="knowledge", file_id=uuid.uuid4())


def test_statistics_http_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_repo(monkeypatch)
    monkeypatch.setattr(export_svc, "enqueue_event", AsyncMock())
    fake_session = SimpleNamespace(commit=AsyncMock())

    async def _fake_session():
        yield fake_session

    overrides = {get_db_session: _fake_session, stats_routes.get_doc_visibility: lambda: stats_svc.visible_to_all}
    for route in iter_api_routes(app):
        if not route.path.startswith("/api/v1/thinktank/statistics"):
            continue
        for dep in route.dependant.dependencies:
            if dep.name in {"_actor", "actor"} and dep.call is not None:
                overrides[dep.call] = _actor

    app.dependency_overrides.update(overrides)
    try:
        client = TestClient(app)
        r1 = client.get("/api/v1/thinktank/statistics?library=all&granularity=week&preset=30d")
        assert r1.status_code == 200
        body = r1.json()
        assert body["data"]["assets"]["total_files"] == 130

        r2 = client.get(f"/api/v1/thinktank/statistics/documents/knowledge/{uuid.uuid4()}")
        assert r2.status_code == 200
        assert r2.json()["data"]["document"]["library"] == "knowledge"

        _stub_repo(monkeypatch)
        r3 = client.get("/api/v1/thinktank/statistics/export?library=all&preset=30d")
        assert r3.status_code == 200
        assert "spreadsheetml.sheet" in r3.headers["content-type"]

        from app.statistics.application import export_ppt

        _stub_repo(monkeypatch)
        monkeypatch.setattr(export_ppt, "enqueue_event", AsyncMock())
        r4 = client.get("/api/v1/thinktank/statistics/export-ppt?library=knowledge&preset=30d")
        assert r4.status_code == 200
        assert "presentationml.presentation" in r4.headers["content-type"]
    finally:
        app.dependency_overrides.clear()


def test_document_visibility_follows_library_levels_and_knowledge_scopes() -> None:
    access = FavoritesAccess.from_levels(
        {
            "thinktank.knowledge": "READ",
            "thinktank.file_type.product": "READ",
            "thinktank.industry_type.sme": "READ",
            "thinktank.proposals": "READ",
        }
    )
    visible = stats_svc.document_visibility(access)
    assert visible("knowledge", "产品", "中小|教育")
    assert not visible("knowledge", "通知", "中小")
    assert not visible("knowledge", "产品", "教育")
    assert not visible("reports", "行业报告", "")
    assert visible("proposals", "方案", "")


@pytest.mark.asyncio
async def test_top_documents_skip_invisible_and_still_fill_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    ids = [uuid.uuid4() for _ in range(5)]
    now = datetime(2026, 11, 26, tzinfo=UTC)

    async def fake_meta(_session: object, keys_by_lib: dict[str, set[uuid.UUID]]) -> dict[object, object]:
        out: dict[object, object] = {}
        for lib, fids in keys_by_lib.items():
            for fid in fids:
                category = "通知" if ids.index(fid) % 2 == 0 else "产品"
                out[(lib, fid)] = (f"doc-{ids.index(fid)}", category, "中小", "", "pdf", 1, "u", now, True)
        return out

    monkeypatch.setattr(rankings, "_fetch_file_meta_map", fake_meta)
    ranked = [("knowledge", fid) for fid in ids]
    meta_map: dict[object, object] = {}
    picked = await rankings._take_visible(
        AsyncMock(),
        ranked,  # type: ignore[arg-type]
        meta_map,  # type: ignore[arg-type]
        visible=lambda _lib, category, _ind: category == "产品",
        limit=2,
    )
    # 第 0、2、4 名是看不到的「通知」，跳过后仍按名次凑满 2 份
    assert picked == [("knowledge", ids[1]), ("knowledge", ids[3])]


@pytest.mark.asyncio
async def test_document_peek_denies_before_reading_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 11, 26, tzinfo=UTC)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        rankings,
        "_fetch_file_meta_map",
        AsyncMock(return_value={("knowledge", fid): ("t", "通知", "中小", "", "pdf", 1, "u", now, True)}),
    )
    session = AsyncMock()
    with pytest.raises(PermissionDeniedError):
        await rankings.fetch_document_peek(session, library="knowledge", file_id=fid, visible=lambda *_: False)
    session.execute.assert_not_awaited()


def test_statistics_export_writes_formula_like_titles_as_text() -> None:
    from openpyxl import Workbook

    from app.statistics.application.export import _write_table

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    _write_table(ws, ["文档名称", "次数"], [['=HYPERLINK("http://x","点我")', 3]])
    cell = ws.cell(row=2, column=1)
    assert cell.data_type == "s"
    assert cell.value == '=HYPERLINK("http://x","点我")'


@pytest.mark.parametrize(
    ("date_from", "date_to"),
    [(date(1, 1, 1), date(2026, 1, 1)), (date(2026, 1, 1), date(9999, 12, 31))],
)
def test_custom_range_out_of_bounds_is_rejected_not_500(date_from: date, date_to: date) -> None:
    """极端日期往前推环比窗口、往后推一天会溢出 date：回 422，不是 OverflowError → 500。"""

    with pytest.raises(ApiError) as caught:
        now = datetime(2026, 11, 30, tzinfo=UTC)
        resolve_time_window(preset="30d", date_from=date_from, date_to=date_to, now_utc=now)
    assert caught.value.http_status == 422


@pytest.mark.asyncio
async def test_export_statistics_ppt_builds_five_native_slides(monkeypatch: pytest.MonkeyPatch) -> None:
    """5 页汇报 PPT 生成后可被 python-pptx 完整读回，且每页带原生图表或表格、空库不崩溃。"""

    from pptx import Presentation

    _stub_repo(monkeypatch)
    # 模拟报告库、方案库均无文档的边界场景
    monkeypatch.setattr(
        repo,
        "fetch_library_totals",
        AsyncMock(
            return_value={
                "knowledge": repo.LibraryAssetSummary("knowledge", 100, 80, 1024 * 1024),
                "reports": repo.LibraryAssetSummary("reports", 0, 0, 0),
                "proposals": repo.LibraryAssetSummary("proposals", 0, 0, 0),
            }
        ),
    )
    events: list[str] = []

    async def _fake_audit(_session: object, *, event_type: str, **_kw: object) -> None:
        events.append(event_type)

    from app.statistics.application import export_ppt

    monkeypatch.setattr(export_ppt, "enqueue_event", _fake_audit)
    payload = await export_ppt.export_statistics_ppt(
        AsyncMock(),
        actor=_actor(),
        query=StatisticsQuery(library="knowledge", granularity="week", preset="30d"),
    )
    prs = Presentation(BytesIO(payload))
    assert len(prs.slides) == 5
    # 第 1 页有圆环图 + 分库表，第 2 页有 2 个条形图，第 4 页有堆叠柱图 + 折线图
    assert any(shape.has_chart for shape in prs.slides[0].shapes)
    assert any(shape.has_table for shape in prs.slides[0].shapes)
    assert sum(1 for shape in prs.slides[1].shapes if shape.has_chart) == 2
    assert sum(1 for shape in prs.slides[3].shapes if shape.has_chart) == 2
    assert events == ["thinktank.statistics.exported"]


def test_favorite_ranking_uses_current_favorites_not_past_clicks() -> None:
    """全部取消收藏后不在当前收藏里：收藏榜按 0 算，不退回日志里历史点过的「收藏」次数。"""

    from app.statistics.repositories import rankings

    gone, kept = ("knowledge", uuid.uuid4()), ("knowledge", uuid.uuid4())
    raw = {gone: (0, 5, 3), kept: (0, 1, 1)}
    order = rankings._rank_top_doc_keys(raw, {kept: 2}, metric_idx=2, use_total_fav=True)  # type: ignore[arg-type]
    assert order == [kept]


def test_every_literal_audit_event_is_registered() -> None:
    """没登记的事件在操作日志里模块只剩 thinktank、动作显示成英文事件名。"""

    import re
    from pathlib import Path

    from app.common.audit_emit import _EVENT_META

    app_dir = Path(__file__).resolve().parents[1] / "app"
    used = {
        name
        for path in app_dir.rglob("*.py")
        for name in re.findall(r'event_type="(thinktank\.[a-z_.]+)"', path.read_text(encoding="utf-8"))
    }
    assert used and used <= set(_EVENT_META), sorted(used - set(_EVENT_META))


async def test_export_filenames_include_custom_date_range(monkeypatch: pytest.MonkeyPatch) -> None:
    from urllib.parse import unquote

    from app.statistics.api import routes

    monkeypatch.setattr(routes, "export_statistics_excel", AsyncMock(return_value=b"xlsx"))
    monkeypatch.setattr(routes, "export_statistics_ppt", AsyncMock(return_value=b"pptx"))
    session = AsyncMock()
    custom_q = StatisticsQuery(
        library="reports",
        granularity="week",
        preset="30d",
        date_from=date(2026, 3, 1),
        date_to=date(2026, 1, 15),
    )
    xlsx_res = await routes.statistics_export(actor=_actor(), session=session, query=custom_q, visible=lambda *_: True)
    pptx_res = await routes.statistics_export_ppt(
        actor=_actor(), session=session, query=custom_q, visible=lambda *_: True
    )
    assert "智库统计简报_reports_2026-01-15_2026-03-01.xlsx" in unquote(xlsx_res.headers["Content-Disposition"])
    assert "智库统计汇报_2026-01-15_2026-03-01.pptx" in unquote(pptx_res.headers["Content-Disposition"])

    preset_q = StatisticsQuery(library="all", granularity="week", preset="7d")
    xlsx_preset = await routes.statistics_export(
        actor=_actor(), session=session, query=preset_q, visible=lambda *_: True
    )
    assert "智库统计简报_all_7d.xlsx" in unquote(xlsx_preset.headers["Content-Disposition"])


def test_ppt_chart_categories_are_not_written_as_formulas() -> None:
    """类型名以 = 开头时，python-pptx 经 xlsxwriter 把它存成图表内嵌表格里的公式。"""

    import zipfile

    from pptx import Presentation

    from app.statistics.application.ppt_charts import add_horizontal_bar_chart
    from app.statistics.application.ppt_theme import Box

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_horizontal_bar_chart(
        slide, Box(0.5, 0.5, 6, 4), [('=HYPERLINK("http://x","点")', 3), ("{=1+1}", 2), ("政策", 1)]
    )
    buffer = BytesIO()
    prs.save(buffer)
    with zipfile.ZipFile(buffer) as deck:
        embedded = [name for name in deck.namelist() if name.endswith(".xlsx")]
        assert embedded
        with zipfile.ZipFile(BytesIO(deck.read(embedded[0]))) as book:
            sheet = book.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet and "<f " not in sheet
