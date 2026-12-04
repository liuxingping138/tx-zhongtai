"""平台概览单测：时间窗口、模块与动作可读化、IAM目录客户端、仓储、全盘聚合、足迹与 Excel 导出。"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from platform_common.errors import (
    ApiError,
    DependencyUnavailableError,
    NotFoundError,
    PermissionDeniedError,
    UnauthenticatedError,
)
from platform_common.route_audit import iter_api_routes
from sqlalchemy.exc import IntegrityError

from app.api.security import get_iam_directory_client, require_authenticated_actor
from app.application import overview as overview_app
from app.application import overview_export, overview_users
from app.core.database import get_db_session
from app.core.iam_directory import AuthenticatedActor, DirectoryUser, IamDirectoryClient
from app.domain.models import AuditEvent, UserPageVisit
from app.domain.overview import (
    NON_BUSINESS_ACTIONS,
    VisitRecordInput,
    bucket_label_for_utc,
    compute_delta_pct,
    format_duration_cn,
    humanize_audit_action,
    module_display_name,
    normalize_module_key,
    resolve_overview_window,
)
from app.main import app
from app.repositories import visits as visits_repo


def _sample_directory() -> list[DirectoryUser]:
    now = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)
    return [
        DirectoryUser(
            id="u-biz-1",
            username="mali",
            display_name="马丽",
            status="active",
            roles=("智库编辑",),
            is_admin=False,
            last_login_at=now - timedelta(hours=2),
            last_seen_at=now - timedelta(minutes=1),
            active_sessions=2,
        ),
        DirectoryUser(
            id="u-biz-2",
            username="gaoxuemei",
            display_name="高雪梅",
            status="active",
            roles=("政企客户经理",),
            is_admin=False,
            last_login_at=now - timedelta(days=12),
            last_seen_at=None,
            active_sessions=0,
        ),
        DirectoryUser(
            id="u-admin",
            username="admin",
            display_name="超级管理员",
            status="active",
            roles=("超级管理员",),
            is_admin=True,
            last_login_at=now - timedelta(minutes=10),
            last_seen_at=now - timedelta(minutes=2),
            active_sessions=1,
        ),
    ]


class _FakeResult:
    def __init__(self, *, scalar_one: Any = None, scalars_list: list[Any] | None = None, rows: list[Any] | None = None):
        self._scalar = scalar_one
        self._scalars = scalars_list or []
        self._rows = rows or []

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def scalar_one(self) -> Any:
        return self._scalar

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return self._rows if self._rows else self._scalars


def test_overview_domain_helpers() -> None:
    now = datetime(2026, 11, 30, 3, 15, tzinfo=UTC)  # 北京 11:15
    w_today = resolve_overview_window(preset="today", now_utc=now)
    assert (w_today.days, w_today.granularity) == (1, "hour")
    assert w_today.bucket_labels[0] == "00时" and w_today.bucket_labels[-1] == "11时"
    assert bucket_label_for_utc(now, "hour") == "11时"

    w_7d = resolve_overview_window(preset="7d", now_utc=now)
    assert (w_7d.date_from, w_7d.date_to, w_7d.days) == ("2026-11-24", "2026-11-30", 7)
    assert bucket_label_for_utc(now, "day") == "11-30"

    w_30d = resolve_overview_window(preset="30d", now_utc=now)
    assert w_30d.days == 30
    w_month = resolve_overview_window(preset="month", now_utc=now)
    assert w_month.date_from == "2026-11-01"
    w_custom = resolve_overview_window(
        preset="7d", date_from=date(2026, 11, 20), date_to=date(2026, 11, 10), now_utc=now
    )
    assert (w_custom.preset, w_custom.date_from, w_custom.date_to, w_custom.days) == (
        "custom",
        "2026-11-10",
        "2026-11-20",
        11,
    )
    w_clamped = resolve_overview_window(
        preset="custom", date_from=date(2024, 1, 1), date_to=date(2026, 11, 30), now_utc=now
    )
    assert w_clamped.days == 366

    assert normalize_module_key("thinktank.knowledge") == "thinktank"
    assert normalize_module_key(None, "/policy/interpretations") == "policy"
    assert normalize_module_key("unknown", "/foo") == "other"
    assert module_display_name("thinktank") == "智库"
    assert module_display_name("unknown") == "其他"
    assert compute_delta_pct(15, 10) == 50.0
    assert compute_delta_pct(5, 0) == 100.0
    assert compute_delta_pct(0, 0) == 0.0
    assert format_duration_cn(0) == "0 分钟"
    assert format_duration_cn(30) == "不足 1 分钟"
    assert format_duration_cn(1800) == "30 分钟"
    assert format_duration_cn(5400) == "1小时 30分"
    assert format_duration_cn(7200) == "2小时"
    assert humanize_audit_action("download", "thinktank.knowledge", "下载《白皮书.pdf》") == "下载《白皮书.pdf》"
    assert (
        humanize_audit_action(
            "preview",
            "thinktank.knowledge",
            "预览资料文件 / 系统管理员 / 72f31dcd-28f7-576c-9fbd-08931a190b8e",
        )
        == "预览资料文件 / 系统管理员"
    )
    assert (
        humanize_audit_action(
            "update",
            "ai.prompts",
            "编辑提示词模板 / 3edaf00e4bd54027afa9384dc9689be4",
        )
        == "编辑提示词模板"
    )
    assert humanize_audit_action("download", "thinktank.knowledge", None) == "下载文件"
    assert "policy" in humanize_audit_action("custom", "policy", None)


@pytest.mark.asyncio
async def test_iam_directory_client_handles_success_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import iam_directory as iam_dir_mod

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/authenticate":
            token = request.read().decode()
            if "bad" in token:
                return httpx.Response(401, json={"code": "UNAUTHENTICATED"})
            if "forbidden" in token:
                return httpx.Response(
                    403, json={"code": "AUTH_PERMISSION_DENIED", "message": "请先修改初始密码后再使用系统"}
                )
            if "boom" in token:
                return httpx.Response(500, json={"code": "INTERNAL_ERROR"})
            return httpx.Response(
                200,
                json={"data": {"user_id": "u1", "username": "mali", "display_name": "马丽", "session_id": "s1"}},
            )
        if request.url.path == "/internal/v1/users/directory":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "items": [
                            {
                                "id": "u1",
                                "username": "mali",
                                "display_name": "马丽",
                                "status": "active",
                                "roles": [{"code": "editor", "name": "智库编辑"}],
                                "is_admin": False,
                                "last_login_at": "2026-11-30T01:00:00+00:00",
                                "last_seen_at": "bad-iso",
                                "active_sessions": 1,
                            }
                        ]
                    }
                },
            )
        return httpx.Response(404)

    client = IamDirectoryClient(
        base_url="http://iam.test",
        service_name="audit-service",
        service_secret="sec",
        transport=httpx.MockTransport(handler),
    )
    error_log = MagicMock()
    monkeypatch.setattr(iam_dir_mod.logger, "error", error_log)
    try:
        actor = await client.authenticate("good-token")
        assert actor.user_id == "u1" and actor.display_name == "马丽"
        with pytest.raises(UnauthenticatedError):
            await client.authenticate("bad-token")
        with pytest.raises(PermissionDeniedError) as forbidden_exc:
            await client.authenticate("forbidden-token")
        assert forbidden_exc.value.http_status == 403
        assert "修改初始密码" in forbidden_exc.value.message
        error_log.assert_not_called()
        with pytest.raises(DependencyUnavailableError):
            await client.authenticate("boom-token")
        error_log.assert_called_once_with("iam_authenticate_failed", status=500)
        users = await client.list_directory_users()
        assert len(users) == 1 and users[0].roles == ("智库编辑",) and users[0].last_seen_at is None
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_visits_repository_upsert_and_queries() -> None:
    now = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)
    rec = VisitRecordInput(
        visit_key="visit-k1",
        user_id="u-biz-1",
        username="mali",
        display_name="马丽",
        session_id="s1",
        module_key="thinktank",
        page_path="/thinktank/knowledge",
        page_title="资料库",
        duration_seconds=120,
        now_utc=now,
    )

    # 1. 新建
    sess_insert = AsyncMock()
    sess_insert.execute = AsyncMock(return_value=_FakeResult(scalar_one=None))
    created = await visits_repo.upsert_page_visit(sess_insert, rec)
    assert created.visit_key == "visit-k1" and created.duration_seconds == 120
    sess_insert.add.assert_called_once()

    # 2. 更新（同用户）
    sess_update = AsyncMock()
    sess_update.execute = AsyncMock(return_value=_FakeResult(scalar_one=created))
    rec2 = VisitRecordInput(**(rec.__dict__ | {"duration_seconds": 360, "now_utc": now + timedelta(minutes=1)}))
    updated = await visits_repo.upsert_page_visit(sess_update, rec2)
    # 隔了 60 秒只能涨 60 秒（+5 秒余量）：前端报 360 被按真实流逝时间封顶
    assert updated is not None and updated.duration_seconds == 120 + 60 + visits_repo.DURATION_SLACK_SECONDS

    # 3. 异用户不覆盖，也不透出对方的记录
    rec_other = VisitRecordInput(**(rec.__dict__ | {"user_id": "u-other", "duration_seconds": 999}))
    untouched = await visits_repo.upsert_page_visit(sess_update, rec_other)
    assert untouched is None
    assert created.duration_seconds == 185

    # 4. 并发插入触发 IntegrityError 后回退更新
    sess_race = AsyncMock()
    sess_race.execute = AsyncMock(side_effect=[_FakeResult(scalar_one=None), _FakeResult(scalar_one=created)])
    sess_race.flush = AsyncMock(side_effect=[IntegrityError("stmt", {}, Exception("dup")), None])
    raced = await visits_repo.upsert_page_visit(sess_race, rec2)
    assert raced is not None and 185 <= raced.duration_seconds < 360

    # 5. 查询方法覆盖
    sess_q = AsyncMock()
    sess_q.execute = AsyncMock(
        side_effect=[
            _FakeResult(scalars_list=[created]),
            _FakeResult(scalars_list=[created]),
            _FakeResult(rows=[("u-biz-1", now)]),
            _FakeResult(scalars_list=[]),
        ]
    )
    assert (
        len(
            await visits_repo.list_visits_in_range(
                sess_q, start_utc=now, end_utc=now, module_key="thinktank", user_id="u-biz-1"
            )
        )
        == 1
    )
    assert len(await visits_repo.list_recent_online_visits(sess_q, since_utc=now, module_key="thinktank")) == 1
    assert await visits_repo.list_latest_visit_time_by_user(sess_q) == {"u-biz-1": now}
    assert await visits_repo.list_business_events_in_range(sess_q, start_utc=now, end_utc=now, user_id="u-biz-1") == []


@pytest.mark.asyncio
async def test_overview_application_dashboard_online_footprint_and_export(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)
    actor_biz = AuthenticatedActor(user_id="u-biz-1", username="mali", display_name="马丽", session_id="s1")

    v_biz = UserPageVisit(
        visit_key="visit-key-0001",
        user_id="u-biz-1",
        username="mali",
        display_name="马丽",
        session_id="s1",
        module_key="thinktank",
        page_path="/thinktank/knowledge",
        page_title="资料库",
        entered_at=now - timedelta(minutes=2),
        last_active_at=now - timedelta(seconds=30),
        duration_seconds=480,
    )
    v_admin = UserPageVisit(
        visit_key="visit-key-admin1",
        user_id="u-admin",
        username="admin",
        display_name="超级管理员",
        session_id="s2",
        module_key="system",
        page_path="/system/audit",
        page_title="操作日志",
        entered_at=now - timedelta(minutes=2),
        last_active_at=now - timedelta(seconds=20),
        duration_seconds=600,
    )
    ev1 = AuditEvent(
        event_id=uuid.uuid4(),
        occurred_at=now - timedelta(minutes=1),
        received_at=now - timedelta(minutes=1),
        source_service="thinktank-service",
        schema_version=1,
        actor_id="u-biz-1",
        actor_name_snapshot="马丽",
        module_code="thinktank.knowledge",
        action_code="download",
        outcome="success",
        summary="下载《2026政企白皮书.pdf》",
    )
    ev2 = AuditEvent(
        event_id=uuid.uuid4(),
        occurred_at=now - timedelta(hours=3),
        received_at=now - timedelta(hours=3),
        source_service="policy-service",
        schema_version=1,
        actor_id="u-biz-1",
        actor_name_snapshot="马丽",
        module_code="policy.interpretations",
        action_code="update",
        outcome="success",
        summary="修订政策解读 1 条",
    )

    session = AsyncMock()
    monkeypatch.setattr(visits_repo, "upsert_page_visit", AsyncMock(return_value=v_biz))
    ignored = await overview_app.record_page_visit(
        session,
        actor_biz,
        overview_app.PageVisitInput(visit_key="visit-login", page_path="/login", page_title="登录"),
        now_utc=now,
    )
    assert ignored == {"recorded": False}
    recorded = await overview_app.record_page_visit(
        session,
        actor_biz,
        overview_app.PageVisitInput(
            visit_key="visit-key-0001",
            page_path="/thinktank/knowledge",
            page_title="资料库",
            module_key="thinktank",
            duration_seconds=480,
        ),
        now_utc=now,
    )
    assert recorded["recorded"] is True and recorded["duration_seconds"] == 480

    async def fake_visits(
        _s: Any, *, start_utc: datetime, end_utc: datetime, module_key: str | None = None, user_id: str | None = None
    ) -> list[UserPageVisit]:
        all_v = [v_biz, v_admin]
        return [
            v
            for v in all_v
            if start_utc <= v.entered_at < end_utc
            and (not module_key or v.module_key == module_key)
            and (not user_id or v.user_id == user_id)
        ]

    async def fake_events(
        _s: Any,
        *,
        start_utc: datetime,
        end_utc: datetime,
        user_id: str | None = None,
        module_key: str | None = None,
    ) -> list[AuditEvent]:
        return [
            e for e in (ev1, ev2) if start_utc <= e.occurred_at < end_utc and (not user_id or e.actor_id == user_id)
        ]

    monkeypatch.setattr(visits_repo, "list_visits_in_range", fake_visits)
    monkeypatch.setattr(visits_repo, "list_business_events_in_range", fake_events)
    monkeypatch.setattr(
        visits_repo,
        "period_totals",
        AsyncMock(return_value=visits_repo.PeriodTotals({"u-biz-1": 3}, {"u-biz-1": 240}, {})),
    )
    monkeypatch.setattr(visits_repo, "list_recent_online_visits", AsyncMock(return_value=[v_biz, v_admin]))
    monkeypatch.setattr(
        visits_repo, "list_latest_visit_time_by_user", AsyncMock(return_value={"u-biz-1": v_biz.last_active_at})
    )

    directory = _sample_directory()
    dash = await overview_app.build_overview_dashboard(
        session, directory, overview_app.OverviewQuery(preset="7d", hide_admin=True), now_utc=now
    )
    assert dash["kpis"]["online_users"] == 1
    assert dash["kpis"]["uv"] == 1
    assert dash["kpis"]["total_accounts"] == 2
    assert dash["kpis"]["pv"] == 1
    assert dash["kpis"]["duration_seconds"] == 480
    assert dash["kpis"]["action_count"] == 2
    # 上一期按人汇总：3 次访问、240 秒 → 本期 1 次、480 秒
    assert dash["kpis"]["pv_delta_pct"] == round((1 - 3) / 3 * 100, 1)
    assert dash["kpis"]["duration_delta_pct"] == 100.0
    assert dash["employees"][0]["display_name"] == "马丽"
    assert dash["employees"][0]["online"] is True
    assert dash["employees"][0]["top_places"][0]["page_title"] == "资料库"
    assert dash["employees"][1]["display_name"] == "高雪梅"

    dash_all = await overview_app.build_overview_dashboard(
        session, directory, overview_app.OverviewQuery(preset="7d", hide_admin=False), now_utc=now
    )
    assert dash_all["kpis"]["online_users"] == 2 and dash_all["kpis"]["total_accounts"] == 3

    online = await overview_users.build_online_users(session, directory, hide_admin=True, now_utc=now)
    assert online["total"] == 1 and online["items"][0]["page_title"] == "资料库"

    footprint = await overview_users.build_user_footprint(
        session, directory, "u-biz-1", overview_app.OverviewQuery(preset="7d"), now_utc=now
    )
    assert footprint["summary"]["duration_seconds"] == 480
    assert footprint["summary"]["actions"] == 2
    assert any("2026政企白皮书" in item["description"] for item in footprint["timeline"])
    assert any("修订政策解读" in item["description"] for item in footprint["timeline"])

    with pytest.raises(NotFoundError):
        await overview_users.build_user_footprint(
            session, directory, "missing-user", overview_app.OverviewQuery(preset="7d"), now_utc=now
        )

    xlsx_bytes, filename = overview_export.export_overview_xlsx(dash)
    assert filename.endswith(".xlsx")
    wb = load_workbook(BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["总览汇总", "模块与页面明细", "员工活跃明细"]


def test_overview_http_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    actor = AuthenticatedActor(user_id="u-biz-1", username="mali", display_name="马丽", session_id="s1")

    async def fake_session():
        yield AsyncMock()

    fake_iam = AsyncMock()
    fake_iam.list_directory_users = AsyncMock(return_value=_sample_directory())

    monkeypatch.setattr(
        overview_app,
        "record_page_visit",
        AsyncMock(return_value={"recorded": True, "visit_key": "k12345678"}),
    )
    sample_dash = {
        "window": {"preset": "7d", "date_from": "2026-11-24", "date_to": "2026-11-30", "days": 7, "granularity": "day"},
        "kpis": {
            "online_users": 1,
            "active_sessions": 1,
            "uv": 1,
            "total_accounts": 2,
            "active_rate": 50.0,
            "uv_delta": 1,
            "pv": 10,
            "pv_delta_pct": 10.0,
            "duration_seconds": 600,
            "avg_daily_duration_seconds": 86,
            "duration_delta_pct": 5.0,
            "action_count": 3,
            "action_delta_pct": 0.0,
        },
        "trend": [],
        "modules": [],
        "employees": [],
    }
    monkeypatch.setattr(overview_app, "build_overview_dashboard", AsyncMock(return_value=sample_dash))
    monkeypatch.setattr(overview_app, "build_online_users", AsyncMock(return_value={"total": 0, "items": []}))
    monkeypatch.setattr(
        overview_app,
        "build_user_footprint",
        AsyncMock(return_value={"user": {"user_id": "u-biz-1"}, "summary": {}, "page_breakdown": [], "timeline": []}),
    )

    app.dependency_overrides[get_db_session] = fake_session
    app.dependency_overrides[get_iam_directory_client] = lambda: fake_iam
    app.dependency_overrides[require_authenticated_actor] = lambda: actor
    for route in iter_api_routes(app):
        if route.path.startswith("/api/v1/audit/overview"):
            for dep in route.dependant.dependencies:
                if getattr(dep.call, "__authz_permission__", None):
                    app.dependency_overrides[dep.call] = lambda: None
    try:
        client = TestClient(app)
        r_visit = client.post(
            "/api/v1/audit/visits",
            json={
                "visit_key": "visit-12345678",
                "page_path": "/thinktank/knowledge",
                "page_title": "资料库",
                "module_key": "thinktank",
                "duration_seconds": 30,
            },
        )
        assert r_visit.status_code == 200 and r_visit.json()["data"]["recorded"] is True

        r_dash = client.get("/api/v1/audit/overview?preset=7d&hide_admin=true")
        assert r_dash.status_code == 200 and r_dash.json()["data"]["kpis"]["pv"] == 10

        r_online = client.get("/api/v1/audit/overview/online")
        assert r_online.status_code == 200 and r_online.json()["data"]["total"] == 0

        r_user = client.get("/api/v1/audit/overview/users/u-biz-1")
        assert r_user.status_code == 200 and r_user.json()["data"]["user"]["user_id"] == "u-biz-1"

        r_exp = client.get("/api/v1/audit/overview/export?preset=7d")
        assert r_exp.status_code == 200
        assert "spreadsheetml" in r_exp.headers["content-type"]

        # M2: 非法/通配符 module_key 返回 422
        assert client.get("/api/v1/audit/overview?module_key=%25").status_code == 422
        assert client.get("/api/v1/audit/overview/online?module_key=unknown").status_code == 422
        assert client.get("/api/v1/audit/overview/users/u-biz-1?module_key=policy%25").status_code == 422
        assert client.get("/api/v1/audit/overview/export?module_key=invalid").status_code == 422

        # M3: 越界日期返回 422（不触发 OverflowError 500）
        assert (
            client.get("/api/v1/audit/overview?preset=custom&date_from=0001-01-01&date_to=2026-01-01").status_code
            == 422
        )
        assert (
            client.get("/api/v1/audit/overview?preset=custom&date_from=2026-01-01&date_to=9999-12-31").status_code
            == 422
        )
        assert (
            client.get(
                "/api/v1/audit/overview/users/u-biz-1?preset=custom&date_from=1999-12-31&date_to=2026-01-01"
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/api/v1/audit/overview/export?preset=custom&date_from=2026-01-01&date_to=2101-01-01"
            ).status_code
            == 422
        )
    finally:
        app.dependency_overrides.clear()


def test_single_past_day_keeps_all_24_hours_and_cross_year_days_do_not_collide() -> None:
    now = datetime(2026, 11, 30, 1, 0, tzinfo=UTC)  # 北京 09:00
    past = resolve_overview_window(date_from=date(2026, 11, 20), date_to=date(2026, 11, 20), now_utc=now)
    assert past.granularity == "hour" and len(past.bucket_labels) == 24
    today = resolve_overview_window(preset="today", now_utc=now)
    assert today.bucket_labels[-1] == "09时"

    long = resolve_overview_window(date_from=date(2025, 11, 30), date_to=date(2026, 11, 30), now_utc=now)
    assert len(long.bucket_labels) == len(set(long.bucket_labels)) == 366
    assert long.bucket_labels[0] == "2025-11-30"
    assert bucket_label_for_utc(now, "day", long.day_format) == "2026-11-30"


@pytest.mark.asyncio
async def test_page_visit_rejects_unknown_paths_and_foreign_visit_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    actor = AuthenticatedActor(user_id="u-1", username="a", display_name="A", session_id="s")
    upsert = AsyncMock(return_value=None)
    monkeypatch.setattr(visits_repo, "upsert_page_visit", upsert)
    session = AsyncMock()

    fake = await overview_app.record_page_visit(
        session, actor, overview_app.PageVisitInput(visit_key="k-12345678", page_path="/made-up", page_title="x")
    )
    assert fake == {"recorded": False}
    upsert.assert_not_awaited()

    taken = await overview_app.record_page_visit(
        session,
        actor,
        overview_app.PageVisitInput(visit_key="k-12345678", page_path="/policy/sources", page_title="信源"),
    )
    assert taken == {"recorded": False}
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_period_totals_aggregates_per_user_and_restricts() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[
            _FakeResult(rows=[("u-1", 3, 240), ("u-admin", 1, 60)]),
            _FakeResult(rows=[("u-1", 2), ("u-2", 1)]),
        ]
    )
    now = datetime(2026, 11, 30, tzinfo=UTC)
    totals = (await visits_repo.period_totals(session, start_utc=now, end_utc=now, module_key="policy")).restricted(
        {"u-1", "u-2"}
    )
    assert (totals.pv, totals.duration_seconds, totals.actions, totals.users) == (3, 240, 3, {"u-1", "u-2"})


def test_overview_boundary_dates_and_non_business_actions_and_like_escape() -> None:
    # M3: 领域层同样拦截 2000-2100 范围外日期，边界值 2000-01-01 和 2100-12-31 正常通过
    now = datetime(2026, 11, 30, tzinfo=UTC)
    w_min = resolve_overview_window(preset="custom", date_from=date(2000, 1, 1), date_to=date(2000, 1, 2), now_utc=now)
    assert w_min.date_from == "2000-01-01"
    w_max = resolve_overview_window(
        preset="custom", date_from=date(2100, 12, 30), date_to=date(2100, 12, 31), now_utc=now
    )
    assert w_max.date_to == "2100-12-31"
    for bad_from, bad_to in (
        (date(1, 1, 1), date(2026, 1, 1)),
        (date(2026, 1, 1), date(9999, 12, 31)),
        (date(1999, 12, 31), date(2000, 1, 1)),
        (date(2100, 12, 31), date(2101, 1, 1)),
    ):
        with pytest.raises(ApiError) as exc_info:
            resolve_overview_window(preset="custom", date_from=bad_from, date_to=bad_to, now_utc=now)
        assert exc_info.value.http_status == 422

    # L4: logout_all 和 password_change 不计入业务操作次数
    assert "logout_all" in NON_BUSINESS_ACTIONS
    assert "password_change" in NON_BUSINESS_ACTIONS

    # M2: _module_condition 正确转义 LIKE 通配符
    compiled = visits_repo._module_condition("a%b_c\\d").compile(compile_kwargs={"literal_binds": True})
    sql_text = str(compiled)
    assert r"a\%b\_c\\d.%" in sql_text
    assert "ESCAPE" in sql_text.upper()
