"""部门管理：部门树的计算、新建 / 挪动 / 删除的校验、用户按部门筛选，以及目录登记。仓储用替身。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from platform_common.errors import ApiError, NotFoundError, VersionConflictError
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.application import departments as service
from app.application import user_admin
from app.application.user_fields import UserChanges
from app.domain import departments as tree
from app.domain.catalog import ACTION_SPECS, MENU_SPECS, RESOURCE_SPECS
from app.domain.enums import GrantLevel, UserStatus
from app.domain.filters import DepartmentScope, UserFilters
from app.domain.models import User
from app.repositories.users import _apply_user_filters

NOW = datetime(2026, 12, 1, tzinfo=UTC)
ACTOR = SimpleNamespace(id=uuid.uuid4(), display_name="管理员")


def _dept(name: str, parent: SimpleNamespace | None = None, **overrides: Any) -> SimpleNamespace:
    base = {
        "id": uuid.uuid4(),
        "parent_id": parent.id if parent else None,
        "leader_id": None,
        "name": name,
        "sort_order": 0,
        "status": "active",
        "version": 1,
        "created_at": NOW,
        "updated_at": NOW,
    }
    return SimpleNamespace(**(base | overrides))


@pytest.fixture
def org() -> SimpleNamespace:
    """研究中心 → 行业研究部 → 一组；另有顶层的财务部。"""

    center = _dept("研究中心")
    research = _dept("行业研究部", center)
    team = _dept("一组", research)
    finance = _dept("财务部")
    return SimpleNamespace(
        center=center, research=research, team=team, finance=finance, rows=[center, research, team, finance]
    )


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, org: SimpleNamespace) -> SimpleNamespace:
    state = SimpleNamespace(events=[], added=[], removed=[], has_users=False, users={})

    async def enqueue(_s: object, *, event_type: str, payload: dict[str, object]) -> None:
        state.events.append((event_type, payload))

    async def remove(_s: object, row: object) -> None:
        state.removed.append(row)

    monkeypatch.setattr(service.outbox_repo, "enqueue", enqueue)
    monkeypatch.setattr(service.repo, "lock_all", AsyncMock(side_effect=lambda _s: list(org.rows)))
    monkeypatch.setattr(service.repo, "list_all", AsyncMock(side_effect=lambda _s: list(org.rows)))
    monkeypatch.setattr(service.repo, "live_user_counts", AsyncMock(return_value={}))
    monkeypatch.setattr(service.repo, "has_live_users", AsyncMock(side_effect=lambda *_a: state.has_users))
    monkeypatch.setattr(service.repo, "add", lambda _s, row: state.added.append(row))
    monkeypatch.setattr(service.repo, "remove", remove)
    monkeypatch.setattr(
        service.repo,
        "users_by_ids",
        AsyncMock(side_effect=lambda _s, ids: {i: state.users[i] for i in ids if i in state.users}),
    )
    return state


class _Session:
    flush = AsyncMock()


def _input(name: str, parent: SimpleNamespace | None = None, **kw: Any) -> service.DepartmentInput:
    return service.DepartmentInput(
        name=name,
        parent_id=parent.id if parent else None,
        sort_order=kw.get("sort", 0),
        status=kw.get("status", "active"),
        leader_id=kw.get("leader"),
    )


# ---------- 树 ----------


def test_tree_descendants_path_and_cycle(org: SimpleNamespace) -> None:
    parents = {row.id: row.parent_id for row in org.rows}
    names = {row.id: row.name for row in org.rows}
    assert tree.descendants(parents, [org.center.id]) == {org.center.id, org.research.id, org.team.id}
    assert tree.path_names(parents, names, org.team.id) == "研究中心 / 行业研究部 / 一组"
    assert tree.depth(parents, org.team.id) == 3
    assert tree.subtree_height(parents, org.center.id) == 3
    assert tree.would_cycle(parents, org.center.id, org.team.id)
    assert tree.would_cycle(parents, org.center.id, org.center.id)
    assert not tree.would_cycle(parents, org.team.id, org.finance.id)
    assert not tree.would_cycle(parents, org.team.id, None)


def test_ancestors_stop_on_dirty_cycle() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    assert tree.ancestors({a: b, b: a}, a) == [b]


# ---------- 新建 / 修改 / 删除 ----------


async def test_create_records_audit_with_parent_name(env: SimpleNamespace, org: SimpleNamespace) -> None:
    out = await service.create_department(_Session(), actor=ACTOR, data=_input(" 二组 ", org.research))  # type: ignore[arg-type]
    assert out["name"] == "二组"
    assert out["path"] == "研究中心 / 行业研究部 / 二组"
    event, payload = env.events[0]
    assert event == "iam.department.created"
    assert payload["parent"] == "行业研究部"


async def test_create_rejects_duplicate_name_under_same_parent(env: SimpleNamespace, org: SimpleNamespace) -> None:
    with pytest.raises(ApiError, match="已有「一组」"):
        await service.create_department(_Session(), actor=ACTOR, data=_input("一组", org.research))  # type: ignore[arg-type]
    # 不同上级下同名可以
    await service.create_department(_Session(), actor=ACTOR, data=_input("一组", org.finance))  # type: ignore[arg-type]


async def test_create_rejects_missing_parent_and_blank_name(env: SimpleNamespace) -> None:
    ghost = SimpleNamespace(id=uuid.uuid4())
    with pytest.raises(ApiError, match="上级部门不存在"):
        await service.create_department(_Session(), actor=ACTOR, data=_input("x", ghost))  # type: ignore[arg-type]
    with pytest.raises(ApiError, match="请填写部门名称"):
        await service.create_department(_Session(), actor=ACTOR, data=_input("  "))  # type: ignore[arg-type]


async def test_move_under_own_child_is_rejected(env: SimpleNamespace, org: SimpleNamespace) -> None:
    with pytest.raises(ApiError, match="下级部门下面"):
        await service.update_department(
            _Session(),  # type: ignore[arg-type]
            actor=ACTOR,
            department_id=org.center.id,
            data=_input("研究中心", org.team),
            version=1,
        )


async def test_move_that_exceeds_max_depth_is_rejected(
    env: SimpleNamespace, org: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tree, "MAX_DEPTH", 3)
    # 研究中心整棵（3 层）挪到财务部下面会变成 4 层
    with pytest.raises(ApiError, match="最多 3 层"):
        await service.update_department(
            _Session(),  # type: ignore[arg-type]
            actor=ACTOR,
            department_id=org.center.id,
            data=_input("研究中心", org.finance),
            version=1,
        )


async def test_update_checks_version_and_logs_changes(env: SimpleNamespace, org: SimpleNamespace) -> None:
    with pytest.raises(VersionConflictError):
        await service.update_department(
            _Session(),
            actor=ACTOR,
            department_id=org.finance.id,
            data=_input("财务部"),
            version=9,  # type: ignore[arg-type]
        )
    out = await service.update_department(
        _Session(),  # type: ignore[arg-type]
        actor=ACTOR,
        department_id=org.finance.id,
        data=_input("财务部", org.center, status="disabled"),
        version=1,
    )
    assert out["version"] == 2 and out["path"] == "研究中心 / 财务部"
    _, payload = env.events[-1]
    assert payload["changes"] == {
        "parent": {"before": "（顶层）", "after": "研究中心"},
        "status": {"before": "active", "after": "disabled"},
    }


async def test_delete_only_empty_departments(env: SimpleNamespace, org: SimpleNamespace) -> None:
    with pytest.raises(ApiError, match="下面还有部门"):
        await service.delete_department(_Session(), actor=ACTOR, department_id=org.research.id)  # type: ignore[arg-type]
    env.has_users = True
    with pytest.raises(ApiError, match="里还有人"):
        await service.delete_department(_Session(), actor=ACTOR, department_id=org.team.id)  # type: ignore[arg-type]
    env.has_users = False
    await service.delete_department(_Session(), actor=ACTOR, department_id=org.team.id)  # type: ignore[arg-type]
    assert env.removed == [org.team]
    assert env.events[-1][0] == "iam.department.deleted"
    with pytest.raises(NotFoundError):
        await service.delete_department(_Session(), actor=ACTOR, department_id=uuid.uuid4())  # type: ignore[arg-type]


async def test_cannot_put_people_into_disabled_department(monkeypatch: pytest.MonkeyPatch) -> None:
    disabled = _dept("旧部门", status="disabled")
    monkeypatch.setattr(service.repo, "get", AsyncMock(return_value=disabled))
    with pytest.raises(ApiError, match="已停用"):
        await service.require_assignable(None, disabled.id)  # type: ignore[arg-type]
    monkeypatch.setattr(service.repo, "get", AsyncMock(return_value=None))
    with pytest.raises(ApiError, match="不存在"):
        await service.require_assignable(None, disabled.id)  # type: ignore[arg-type]


async def test_names_for_users_skips_bad_ids_and_unassigned(
    monkeypatch: pytest.MonkeyPatch, org: SimpleNamespace
) -> None:
    alice, bob = uuid.uuid4(), uuid.uuid4()
    lookup = AsyncMock(return_value={alice: org.team.id})
    monkeypatch.setattr(service.repo, "user_departments", lookup)
    monkeypatch.setattr(service.repo, "list_all", AsyncMock(return_value=org.rows))
    names = await service.names_for_users(None, [str(alice), str(bob), "登录失败的用户名", str(alice)])  # type: ignore[arg-type]
    assert names == {str(alice): "研究中心 / 行业研究部 / 一组"}
    assert lookup.await_args.args[1] == [alice, bob]


# ---------- 用户按部门筛选 ----------


async def test_filter_by_parent_includes_sub_departments(env: SimpleNamespace, org: SimpleNamespace) -> None:
    resolved = await service.resolve_filters(None, UserFilters(department_id=[str(org.center.id), "bad-id"]))  # type: ignore[arg-type]
    assert resolved.department_scope == DepartmentScope(
        ids=frozenset({org.center.id, org.research.id, org.team.id}), include_none=False
    )
    none_only = await service.resolve_filters(None, UserFilters(department_id=[tree.NO_DEPARTMENT]))  # type: ignore[arg-type]
    assert none_only.department_scope == DepartmentScope(ids=frozenset(), include_none=True)
    assert (await service.resolve_filters(None, UserFilters())).department_scope is None  # type: ignore[arg-type]


def _sql(stmt: object) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))  # type: ignore[attr-defined]


def test_department_scope_sql() -> None:
    dept = uuid.uuid4()
    both = _sql(
        _apply_user_filters(select(User), UserFilters(department_scope=DepartmentScope(frozenset({dept}), True)))
    )
    assert "iam_users.department_id IN" in both and "iam_users.department_id IS NULL" in both and " OR " in both
    nothing = _sql(_apply_user_filters(select(User), UserFilters(department_scope=DepartmentScope(frozenset(), False))))
    assert "false" in nothing.lower()


# ---------- 负责人 ----------


def _person(name: str, status: str = "active") -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), username=name.lower(), display_name=name, status=status)


async def test_leader_is_optional_and_audited(env: SimpleNamespace, org: SimpleNamespace) -> None:
    boss = _person("Wang")
    env.users[boss.id] = boss
    out = await service.update_department(
        _Session(),  # type: ignore[arg-type]
        actor=ACTOR,  # type: ignore[arg-type]
        department_id=org.finance.id,
        data=_input("财务部", leader=boss.id),
        version=1,
    )
    assert out["leader"] == {"id": str(boss.id), "username": "wang", "display_name": "Wang", "status": "active"}
    assert env.events[-1][1]["changes"]["leader"] == {"before": "（未设置）", "after": "Wang（wang）"}

    # 不填负责人照样能保存
    out = await service.update_department(
        _Session(),
        actor=ACTOR,
        department_id=org.finance.id,
        data=_input("财务部"),
        version=2,  # type: ignore[arg-type]
    )
    assert out["leader"] is None and org.finance.leader_id is None


async def test_leader_must_be_a_live_active_account(env: SimpleNamespace, org: SimpleNamespace) -> None:
    gone, off = _person("Gone", "deleted"), _person("Off", "disabled")
    env.users.update({gone.id: gone, off.id: off})
    with pytest.raises(ApiError, match="不存在或已删除"):
        await service.create_department(_Session(), actor=ACTOR, data=_input("新部", leader=gone.id))  # type: ignore[arg-type]
    with pytest.raises(ApiError, match="已停用"):
        await service.create_department(_Session(), actor=ACTOR, data=_input("新部", leader=off.id))  # type: ignore[arg-type]
    # 原来的负责人后来停用了：不改负责人时照常保存别的字段
    org.finance.leader_id = off.id
    await service.update_department(
        _Session(),  # type: ignore[arg-type]
        actor=ACTOR,  # type: ignore[arg-type]
        department_id=org.finance.id,
        data=_input("财务中心", leader=off.id),
        version=1,
    )
    assert org.finance.name == "财务中心"


# ---------- 改人时调部门 ----------


async def test_moving_user_to_department_is_audited(monkeypatch: pytest.MonkeyPatch, org: SimpleNamespace) -> None:
    user = SimpleNamespace(
        id=uuid.uuid4(),
        username="zs",
        display_name="张三",
        phone="",
        email="",
        status=UserStatus.ACTIVE,
        must_change_password=False,
        last_login_at=None,
        last_login_ip="",
        department_id=None,
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    events: list[tuple[str, dict[str, Any]]] = []

    async def enqueue(_s: object, *, event_type: str, payload: dict[str, Any]) -> None:
        events.append((event_type, payload))

    monkeypatch.setattr(user_admin.user_repo, "get_user_for_update", AsyncMock(return_value=user))
    monkeypatch.setattr(user_admin, "assert_can_manage_target", AsyncMock())
    monkeypatch.setattr(user_admin.outbox_repo, "enqueue", enqueue)
    monkeypatch.setattr(service.repo, "get", AsyncMock(return_value=org.research))
    monkeypatch.setattr(service.repo, "list_all", AsyncMock(return_value=org.rows))

    out = await user_admin.update_user(
        None,  # type: ignore[arg-type]
        ACTOR,  # type: ignore[arg-type]
        user.id,
        UserChanges(version=1, change_department=True, department_id=org.research.id),
    )
    assert out["department_id"] == str(org.research.id)
    assert out["department_name"] == "研究中心 / 行业研究部"
    assert events[0][1]["changes"]["department"] == {"before": "未分配", "after": "研究中心 / 行业研究部"}

    # 没传部门（change_department=False）时不动
    await user_admin.update_user(None, ACTOR, user.id, UserChanges(version=2, display_name="张三丰"))  # type: ignore[arg-type]
    assert user.department_id == org.research.id


# ---------- 目录 ----------


def test_departments_menu_sits_right_after_users() -> None:
    by_code = {spec.code: spec for spec in RESOURCE_SPECS}
    assert (by_code["system.departments"].name, by_code["system.departments"].parent_code) == ("部门管理", "system")
    levels = {s.action_code: s.required_level for s in ACTION_SPECS if s.resource_code == "system.departments"}
    assert levels == {
        "list": GrantLevel.READ,
        "create": GrantLevel.MANAGE,
        "update": GrantLevel.MANAGE,
        "delete": GrantLevel.MANAGE,
    }
    system_menus = sorted((m for m in MENU_SPECS if m.parent_code == "menu.system"), key=lambda m: m.sort_order)
    assert [m.code for m in system_menus][:2] == ["menu.system.users", "menu.system.departments"]
    assert len({m.sort_order for m in system_menus}) == len(system_menus)


# ---------- 导入时「部门」一格对到哪个部门 ----------


def test_resolve_import_value_by_path_then_unique_name() -> None:
    top = tree.DepartmentRef(id=uuid.uuid4(), path="产品部", name="产品部", active=True)
    a = tree.DepartmentRef(id=uuid.uuid4(), path="研究中心 / 一组", name="一组", active=True)
    b = tree.DepartmentRef(id=uuid.uuid4(), path="产品部 / 一组", name="一组", active=True)
    refs = [top, a, b]
    assert tree.resolve_import_value("", refs) == (None, "")
    assert tree.resolve_import_value(" 产品部 ", refs) == (top.id, "")
    for spelled in ("研究中心/一组", "研究中心 ／ 一组", "研究中心>一组"):
        assert tree.resolve_import_value(spelled, refs) == (a.id, "")
    _, error = tree.resolve_import_value("一组", refs)
    assert "写完整路径" in error
    # 写了路径但路径不存在时不退回按名称找，免得放错地方
    _, error = tree.resolve_import_value("市场部 / 一组", refs)
    assert "没有叫「市场部 / 一组」的部门" in error


# ---------- 操作日志按部门筛选 ----------


async def test_member_ids_expand_to_sub_departments(monkeypatch: pytest.MonkeyPatch, org: SimpleNamespace) -> None:
    seen: dict[str, Any] = {}
    person = uuid.uuid4()

    async def members(_s: object, ids: Any, *, include_none: bool) -> list[uuid.UUID]:
        seen.update(ids=set(ids), include_none=include_none)
        return [person]

    monkeypatch.setattr(service.repo, "list_all", AsyncMock(return_value=org.rows))
    monkeypatch.setattr(service.repo, "member_ids", members)
    out = await service.member_ids(None, [str(org.research.id), "bad-id"], include_none=False)  # type: ignore[arg-type]
    assert out == [str(person)]
    assert seen == {"ids": {org.research.id, org.team.id}, "include_none": False}


async def test_member_ids_sql_includes_unassigned_when_asked() -> None:
    from app.repositories import departments as repo

    captured: list[str] = []

    class _Capture:
        async def scalars(self, stmt: object) -> Any:
            captured.append(_sql(stmt))
            return SimpleNamespace(all=lambda: [])

    await repo.member_ids(_Capture(), [uuid.uuid4()], include_none=True)  # type: ignore[arg-type]
    assert "iam_users.department_id IN" in captured[0] and "iam_users.department_id IS NULL" in captured[0]
    assert await repo.member_ids(_Capture(), [], include_none=False) == []  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["研究/开发", "研究 / 开发", "研究 > 开发", "研究／开发", "研究 ＞ 开发"])
def test_department_names_cannot_contain_path_separators(name: str) -> None:
    """名字里带「/」「>」：导出的完整路径再导回来会被拆成几级，永远对不上这个部门。"""

    with pytest.raises(ApiError, match="分隔符"):
        service._clean(_input(name))
