"""操作日志显示操作人部门：一页只问一次身份服务；身份服务连不上时日志照常显示，部门空着。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx

from app.application.query import with_departments
from app.application.schemas import AuditEventOut
from app.core.iam_directory import IamDirectoryClient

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
