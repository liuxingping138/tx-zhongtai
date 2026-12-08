"""内部身份校验与用户目录接口单测。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api import internal as internal_api
from app.application import directory
from app.core.config import get_settings
from app.core.database import get_db_session
from app.domain.catalog import SUPERADMIN_ROLE_CODE
from app.domain.enums import RoleStatus, UserStatus
from app.main import app


@pytest.mark.asyncio
async def test_list_user_directory_aggregates_roles_admin_and_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    u_admin = SimpleNamespace(
        id=uuid.uuid4(),
        username="admin",
        display_name="超级管理员",
        status=UserStatus.ACTIVE,
        last_login_at=datetime(2026, 11, 30, 1, 0, tzinfo=UTC),
    )
    u_biz = SimpleNamespace(
        id=uuid.uuid4(),
        username="mali",
        display_name="马丽",
        status=UserStatus.ACTIVE,
        last_login_at=None,
    )
    r_super = SimpleNamespace(code=SUPERADMIN_ROLE_CODE, name="超级管理员", is_builtin=True, status=RoleStatus.ACTIVE)
    r_editor = SimpleNamespace(code="editor", name="智库编辑", is_builtin=False, status=RoleStatus.ACTIVE)
    r_disabled = SimpleNamespace(code="old", name="停用角色", is_builtin=False, status=RoleStatus.DISABLED)

    monkeypatch.setattr(directory.users_repo, "list_all_live_users", AsyncMock(return_value=[u_admin, u_biz]))
    monkeypatch.setattr(
        directory.users_repo,
        "roles_for_users",
        AsyncMock(return_value={u_admin.id: [r_super], u_biz.id: [r_editor, r_disabled]}),
    )
    sess1 = SimpleNamespace(last_seen_at=datetime(2026, 11, 30, 2, 0, tzinfo=UTC))
    sess2 = SimpleNamespace(last_seen_at=datetime(2026, 11, 30, 2, 5, tzinfo=UTC))
    monkeypatch.setattr(
        directory.sessions_repo,
        "list_active_sessions",
        AsyncMock(return_value=[(sess1, u_biz), (sess2, u_biz)]),
    )

    items = await directory.list_user_directory(AsyncMock())
    assert len(items) == 2
    assert items[0]["username"] == "admin"
    assert items[0]["is_admin"] is True
    assert items[0]["active_sessions"] == 0
    assert items[1]["username"] == "mali"
    assert items[1]["is_admin"] is False
    assert items[1]["roles"] == [{"code": "editor", "name": "智库编辑"}]
    assert items[1]["active_sessions"] == 2
    assert items[1]["last_seen_at"] == sess2.last_seen_at.isoformat()


def test_internal_authenticate_and_directory_http(monkeypatch: pytest.MonkeyPatch) -> None:
    uid = uuid.uuid4()
    sid = uuid.uuid4()
    fake_settings = SimpleNamespace(
        internal_caller_secrets={
            "audit-service": "test-secret",
            "thinktank-service": "thinktank-secret",
            "policy-service": "policy-secret",
        }
    )

    async def fake_session():
        yield AsyncMock()

    monkeypatch.setattr(
        internal_api,
        "principal_from_access_token",
        AsyncMock(
            return_value=SimpleNamespace(
                user=SimpleNamespace(id=uid, username="mali", display_name="马丽", must_change_password=False),
                session=SimpleNamespace(id=sid),
            )
        ),
    )
    monkeypatch.setattr(
        directory,
        "list_user_directory",
        AsyncMock(return_value=[{"id": str(uid), "username": "mali", "display_name": "马丽"}]),
    )
    app.dependency_overrides[get_settings] = lambda: fake_settings
    app.dependency_overrides[get_db_session] = fake_session
    try:
        client = TestClient(app)
        headers = {"X-Internal-Service": "audit-service", "X-Internal-Token": "test-secret"}
        resp = client.post("/internal/v1/authenticate", json={"access_token": "tok"}, headers=headers)
        assert resp.status_code == 200
        assert resp.json()["data"] == {
            "user_id": str(uid),
            "username": "mali",
            "display_name": "马丽",
            "session_id": str(sid),
        }

        resp_dir = client.get("/internal/v1/users/directory", headers=headers)
        assert resp_dir.status_code == 200
        assert resp_dir.json()["data"]["items"][0]["username"] == "mali"

        # 其他服务带着自己合法的内部密钥也拿不到全员名录
        other = {"X-Internal-Service": "policy-service", "X-Internal-Token": "policy-secret"}
        assert client.get("/internal/v1/users/directory", headers=other).status_code == 403

        # 操作日志按操作人查部门：同样只给审计服务
        names = AsyncMock(return_value={str(uid): "研究部"})
        monkeypatch.setattr(internal_api.departments, "names_for_users", names)
        body = {"user_ids": [str(uid), "not-a-uuid"]}
        resp_dept = client.post("/internal/v1/users/departments", json=body, headers=headers)
        assert resp_dept.status_code == 200
        assert resp_dept.json()["data"]["items"] == {str(uid): "研究部"}
        assert client.post("/internal/v1/users/departments", json=body, headers=other).status_code == 403
        too_many = {"user_ids": [str(uuid.uuid4()) for _ in range(201)]}
        assert client.post("/internal/v1/users/departments", json=too_many, headers=headers).status_code == 422

        # 部门树给审计和智库用；部门成员和用户名录仍只给审计服务
        thinktank = {"X-Internal-Service": "thinktank-service", "X-Internal-Token": "thinktank-secret"}
        tree = [{"id": "d1", "parent_id": None, "name": "研究部", "path": "研究部", "status": "active"}]
        monkeypatch.setattr(internal_api.departments, "options", AsyncMock(return_value=tree))
        members = AsyncMock(return_value=[str(uid)])
        monkeypatch.setattr(internal_api.departments, "member_ids", members)
        assert client.get("/internal/v1/departments", headers=headers).json()["data"]["items"] == tree
        assert client.get("/internal/v1/departments", headers=thinktank).json()["data"]["items"] == tree
        assert client.get("/internal/v1/departments", headers=other).status_code == 403
        assert client.get("/internal/v1/users/directory", headers=thinktank).status_code == 403
        pick = {"department_ids": ["d1"], "include_none": True}
        resp_members = client.post("/internal/v1/departments/members", json=pick, headers=headers)
        assert resp_members.json()["data"]["user_ids"] == [str(uid)]
        assert members.await_args.kwargs == {"include_none": True}
        assert client.post("/internal/v1/departments/members", json=pick, headers=thinktank).status_code == 403
        assert client.post("/internal/v1/departments/members", json=pick, headers=other).status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_internal_authenticate_rejects_must_change_password(monkeypatch: pytest.MonkeyPatch) -> None:
    uid = uuid.uuid4()
    sid = uuid.uuid4()
    fake_settings = SimpleNamespace(internal_caller_secrets={"audit-service": "test-secret"})

    async def fake_session():
        yield AsyncMock()

    monkeypatch.setattr(
        internal_api,
        "principal_from_access_token",
        AsyncMock(
            return_value=SimpleNamespace(
                user=SimpleNamespace(id=uid, username="mali", display_name="马丽", must_change_password=True),
                session=SimpleNamespace(id=sid),
            )
        ),
    )
    app.dependency_overrides[get_settings] = lambda: fake_settings
    app.dependency_overrides[get_db_session] = fake_session
    try:
        client = TestClient(app)
        headers = {"X-Internal-Service": "audit-service", "X-Internal-Token": "test-secret"}
        resp = client.post("/internal/v1/authenticate", json={"access_token": "tok"}, headers=headers)
        assert resp.status_code == 403
        assert resp.json()["code"] == "AUTH_PERMISSION_DENIED"
    finally:
        app.dependency_overrides.clear()
