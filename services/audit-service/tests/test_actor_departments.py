"""操作日志的操作人部门：显示时一页只问一次身份服务、连不上部门空着；按部门筛选时连不上报 503。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
from platform_common.errors import DependencyUnavailableError
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.application.query import resolve_department, with_departments
from app.application.schemas import AuditEventOut
from app.core.iam_directory import IamDirectoryClient
from app.domain.filters import EventFilters
from app.domain.models import AuditEvent
from app.repositories import events as event_repo

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _event(actor_id: str | None) -> AuditEventOut:
    return AuditEventOut(
        id="1",
        event_id="e",
        occurred_at=NOW,
        received_at=NOW,
        source_service="iam-service",
        schema_version=1,
        request_id=None,
        actor_id=actor_id,
        actor_name_snapshot=None,
        module_code=None,
        action_code=None,
        target_type=None,
        target_id=None,
        outcome="success",
        error_code=None,
        client_ip=None,
        user_agent=None,
        changes=None,
        summary=None,
        duration_ms=None,
    )


def _client(handler: httpx.MockTransport) -> IamDirectoryClient:
    return IamDirectoryClient(
        base_url="http://iam", service_name="audit-service", service_secret="s", transport=handler
    )


async def test_one_call_per_page_and_departments_filled() -> None:
    calls: list[list[str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/users/departments"
        assert request.headers["X-Internal-Service"] == "audit-service"
        ids = json.loads(request.content)["user_ids"]
        calls.append(ids)
        return httpx.Response(200, json={"data": {"items": {"u1": "研究部"}}})

    items = [_event("u1"), _event("u1"), _event("u2"), _event(None)]
    out = await with_departments(items, _client(httpx.MockTransport(handle)))
    assert calls == [["u1", "u2"]]
    assert [item.actor_department for item in out] == ["研究部", "研究部", None, None]


async def test_iam_down_or_erroring_leaves_departments_empty() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    out = await with_departments([_event("u1")], _client(httpx.MockTransport(boom)))
    assert out[0].actor_department is None

    out = await with_departments([_event("u1")], _client(httpx.MockTransport(lambda _r: httpx.Response(503))))
    assert out[0].actor_department is None


async def test_no_actors_means_no_call() -> None:
    def never(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("不该调用身份服务")

    out = await with_departments([_event(None)], _client(httpx.MockTransport(never)))
    assert out[0].actor_department is None


# ---------- 按部门筛选 ----------


async def test_department_filter_turns_into_actor_ids() -> None:
    bodies: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/departments/members"
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"data": {"user_ids": ["u1", "u9"]}})

    client = _client(httpx.MockTransport(handle))
    out = await resolve_department(EventFilters(actor_department=["d1", "none"]), client)
    assert out.actor_ids == ("u1", "u9")
    assert bodies == [{"department_ids": ["d1"], "include_none": True}]

    # 没选部门：不问身份服务，也不加条件
    def never(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("没选部门不该调用身份服务")

    assert (await resolve_department(EventFilters(), _client(httpx.MockTransport(never)))).actor_ids is None


async def test_department_filter_fails_loudly_when_iam_is_down() -> None:
    """筛选拿不到成员不能当作没筛：那样会把全部日志当成这个部门的。"""

    client = _client(httpx.MockTransport(lambda _r: httpx.Response(503)))
    with pytest.raises(DependencyUnavailableError):
        await resolve_department(EventFilters(actor_department=["d1"]), client)


def test_actor_ids_sql() -> None:
    def sql(filters: EventFilters) -> str:
        stmt = event_repo.apply_filters(select(AuditEvent), filters)
        return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))

    assert "audit_events.actor_id IN ('u1', 'u2')" in sql(EventFilters(actor_ids=("u1", "u2")))
    # 部门里一个人都没有：查不到，而不是不筛
    assert "false" in sql(EventFilters(actor_ids=())).lower()
    assert "actor_id IN" not in sql(EventFilters())


async def test_department_options_come_from_iam() -> None:
    tree = [{"id": "d1", "parent_id": None, "name": "研究部", "path": "研究部", "status": "active"}]

    def handle(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", "/internal/v1/departments")
        return httpx.Response(200, json={"data": {"items": tree}})

    assert await _client(httpx.MockTransport(handle)).department_tree() == tree


async def test_rejected_internal_credentials_are_a_dependency_error_not_a_logout() -> None:
    """IAM 拒收的是本服务的内部密钥（配置错）：回 503，不能当成用户未登录让前端掉登录。"""

    from platform_common.errors import UnauthenticatedError

    rejected = httpx.Response(401, json={"code": "INTERNAL_CALLER_REJECTED", "message": "内部调用凭据无效"})
    with pytest.raises(DependencyUnavailableError):
        await _client(httpx.MockTransport(lambda _r: rejected)).authenticate("token")
    expired = httpx.Response(401, json={"code": "AUTH_UNAUTHENTICATED", "message": "未认证"})
    with pytest.raises(UnauthenticatedError):
        await _client(httpx.MockTransport(lambda _r: expired)).authenticate("token")
