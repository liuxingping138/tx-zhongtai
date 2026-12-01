"""按权限反查人员与 Excel 导出的单元测试。"""

from __future__ import annotations

import uuid
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from openpyxl import load_workbook
from platform_common.errors import ApiError, NotFoundError

from app.application import permission_holders
from app.domain.enums import NodeType, UserStatus


def _res(
    code: str,
    name: str,
    *,
    node_type: str = NodeType.RESOURCE,
    published: bool = True,
    parent_id: uuid.UUID | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        code=code,
        name=name,
        node_type=node_type,
        published=published,
        parent_id=parent_id,
    )


def _user(username: str, display_name: str, *, status: str = UserStatus.ACTIVE) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), username=username, display_name=display_name, status=status)


@pytest.fixture(autouse=True)
def departments(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """部门查询换成替身：{用户 id: 部门}，测试里按需往里填。"""

    names: dict[str, str] = {}
    monkeypatch.setattr(
        permission_holders.department_service, "names_for_users", AsyncMock(side_effect=lambda *_a: names)
    )
    return names


def _role(name: str) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), name=name)


async def test_list_permission_holders_merges_role_and_direct_grants(
    monkeypatch: pytest.MonkeyPatch, departments: dict[str, str]
) -> None:
    root = _res("codebook", "码表管理", node_type=NodeType.DIRECTORY)
    sub = _res("codebook.thinktank", "智库码表", node_type=NodeType.DIRECTORY, parent_id=root.id)
    target = _res("codebook.thinktank_industries", "行业类别码表", parent_id=sub.id)
    alice = _user("alice", "张爱丽")
    bob = _user("bob", "李波")
    departments[str(bob.id)] = "研究中心 / 产品部"
    disabled = _user("carl", "王已停", status=UserStatus.DISABLED)
    r_exp = _role("导出角色")
    r_mgr = _role("管理角色")

    monkeypatch.setattr(
        permission_holders.resource_repo, "list_all_resources", AsyncMock(return_value=[root, sub, target])
    )
    monkeypatch.setattr(
        permission_holders.resource_repo,
        "list_resource_grant_sources",
        AsyncMock(
            return_value=[
                # alice：角色给 EXPORT + 单独授权给 MANAGE -> 合并为 FULL
                (target.id, alice, "EXPORT", r_exp),
                (target.id, alice, "MANAGE", None),
                # bob：只有 MANAGE（不可导出）
                (target.id, bob, "MANAGE", r_mgr),
                # carl：已停用账号，FULL
                (target.id, disabled, "FULL", r_mgr),
            ]
        ),
    )

    # 筛选 FULL：只有活跃的 alice（EXPORT + MANAGE 合并得 FULL）命中
    res_full = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="codebook.thinktank_industries",
        required_level="FULL",
    )
    assert res_full["resource"] == {
        "code": "codebook.thinktank_industries",
        "name": "行业类别码表",
        "group_name": "码表管理 · 智库码表",
    }
    assert res_full["total"] == 1
    assert res_full["items"][0]["username"] == "alice"
    assert res_full["items"][0]["effective_level"] == "FULL"
    assert len(res_full["items"][0]["sources"]) == 2

    # 筛选 EXPORT：bob 只有 MANAGE，不命中；默认不含停用账号
    res_export = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="codebook.thinktank_industries",
        required_level="EXPORT",
    )
    assert [u["username"] for u in res_export["items"]] == ["alice"]

    # 筛选 MANAGE + 含停用账号：alice、bob、carl 均命中且活跃在前
    res_mgr = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="codebook.thinktank_industries",
        required_level="MANAGE",
        include_disabled=True,
    )
    assert [u["username"] for u in res_mgr["items"]] == ["alice", "bob", "carl"]

    # 关键词过滤
    res_kw = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="codebook.thinktank_industries",
        required_level="MANAGE",
        keyword="李波",
    )
    assert [u["username"] for u in res_kw["items"]] == ["bob"]
    assert res_kw["items"][0]["department_name"] == "研究中心 / 产品部"

    # 关键词也按部门找；没分配部门的人部门是空串
    res_dept = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="codebook.thinktank_industries",
        required_level="MANAGE",
        keyword="产品部",
    )
    assert [u["username"] for u in res_dept["items"]] == ["bob"]
    assert res_mgr["items"][0]["department_name"] == ""


async def test_download_requires_parent_library_and_favorites_derives_from_libraries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tt = _res("thinktank", "智库", node_type=NodeType.DIRECTORY)
    know = _res("thinktank.knowledge", "资料库", parent_id=tt.id)
    dl = _res("thinktank.knowledge.download", "资料库下载", parent_id=know.id)
    fav = _res("thinktank.favorites", "我的收藏", parent_id=tt.id)
    has_both = _user("u1", "有库有下载")
    orphan_dl = _user("u2", "仅残留下载")
    role = _role("智库阅读")

    monkeypatch.setattr(
        permission_holders.resource_repo, "list_all_resources", AsyncMock(return_value=[tt, know, dl, fav])
    )
    monkeypatch.setattr(
        permission_holders.resource_repo,
        "list_resource_grant_sources",
        AsyncMock(
            return_value=[
                (know.id, has_both, "READ", role),
                (dl.id, has_both, "READ", role),
                (dl.id, orphan_dl, "READ", None),
            ]
        ),
    )

    dl_res = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="thinktank.knowledge.download",
        required_level="READ",
    )
    assert [u["username"] for u in dl_res["items"]] == ["u1"]
    assert dl_res["resource"]["group_name"] == "智库"

    fav_res = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="thinktank.favorites",
        required_level="READ",
    )
    assert [u["username"] for u in fav_res["items"]] == ["u1"]
    assert fav_res["items"][0]["sources"][0]["role_name"] == "智库子库自动包含"


async def test_scope_holders_are_capped_by_library_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """数据范围的实际能力 = 范围档位 ∩ 子库档位：子库被收回的不算持有人，子库只给 MANAGE 的范围 FULL 只剩管理。"""

    tt = _res("thinktank", "智库", node_type=NodeType.DIRECTORY)
    know = _res("thinktank.knowledge", "资料库", parent_id=tt.id)
    dim = _res("thinktank.knowledge.file_type", "文件类型范围", node_type=NodeType.DIRECTORY, parent_id=know.id)
    scope = _res("thinktank.file_type.product", "文件类型：产品", parent_id=dim.id)
    manager = _user("m1", "子库管理")
    orphan = _user("m2", "子库已收回")
    role = _role("资料库管理")

    monkeypatch.setattr(
        permission_holders.resource_repo, "list_all_resources", AsyncMock(return_value=[tt, know, dim, scope])
    )
    monkeypatch.setattr(
        permission_holders.resource_repo,
        "list_resource_grant_sources",
        AsyncMock(
            return_value=[
                (know.id, manager, "MANAGE", role),
                (scope.id, manager, "FULL", role),
                (scope.id, orphan, "FULL", None),
            ]
        ),
    )

    read = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="thinktank.file_type.product",
        required_level="READ",
    )
    assert [u["username"] for u in read["items"]] == ["m1"]
    assert read["items"][0]["effective_level"] == "MANAGE"

    export = await permission_holders.list_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="thinktank.file_type.product",
        required_level="EXPORT",
    )
    assert export["total"] == 0


async def test_invalid_level_and_missing_resource(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(permission_holders.resource_repo, "list_all_resources", AsyncMock(return_value=[]))
    with pytest.raises(ApiError):
        await permission_holders.list_permission_holders(
            object(),  # type: ignore[arg-type]
            resource_code="thinktank.knowledge",
            required_level="INVALID",
        )
    with pytest.raises(NotFoundError):
        await permission_holders.list_permission_holders(
            object(),  # type: ignore[arg-type]
            resource_code="unknown.module",
            required_level="READ",
        )


async def test_export_permission_holders_escapes_formulas_and_enqueues_audit(
    monkeypatch: pytest.MonkeyPatch, departments: dict[str, str]
) -> None:
    tt = _res("thinktank", "智库", node_type=NodeType.DIRECTORY)
    know = _res("thinktank.knowledge", "资料库", parent_id=tt.id)
    evil = _user("alice", "=CMD|' /C calc'!A0")
    departments[str(evil.id)] = "研究部"
    actor = _user("admin", "系统管理员")
    role = _role("智库导出")
    enqueued = AsyncMock()

    monkeypatch.setattr(permission_holders.resource_repo, "list_all_resources", AsyncMock(return_value=[tt, know]))
    monkeypatch.setattr(
        permission_holders.resource_repo,
        "list_resource_grant_sources",
        AsyncMock(return_value=[(know.id, evil, "EXPORT", role)]),
    )
    monkeypatch.setattr(permission_holders.outbox_repo, "enqueue", enqueued)

    payload, filename = await permission_holders.export_permission_holders(
        object(),  # type: ignore[arg-type]
        resource_code="thinktank.knowledge",
        required_level="EXPORT",
        actor=actor,  # type: ignore[arg-type]
    )
    assert filename == "权限人员清单_资料库.xlsx"
    wb = load_workbook(BytesIO(payload))
    ws = wb.active
    assert ws is not None
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == ("用户名", "姓名", "部门", "账号状态", "目标资源", "筛选能力", "实际生效档位", "权限来源")
    assert rows[1][0] == "alice"
    assert rows[1][1] == "=CMD|' /C calc'!A0"
    assert ws["B2"].data_type == "s"
    assert rows[1][2] == "研究部"
    assert rows[1][6] == "查看和导出"
    assert "智库导出（查看和导出）" in str(rows[1][7])
    enqueued.assert_awaited_once()
    assert enqueued.await_args.kwargs["event_type"] == "iam.permissions.holders_exported"
