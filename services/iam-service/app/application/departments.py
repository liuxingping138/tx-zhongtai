"""部门管理（系统管理 → 部门管理，资源 system.departments）：维护公司组织架构，写操作上报审计。

部门只表示人在哪，不参与权限判定：能用哪些模块仍由角色和单独授权决定。
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from platform_common.clock import format_beijing, utcnow
from platform_common.errors import ApiError, ErrorCode, NotFoundError, VersionConflictError
from platform_common.filters import filter_values
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.user_fields import user_public
from app.domain import departments as tree
from app.domain.enums import UserStatus
from app.domain.filters import DepartmentScope, UserFilters
from app.domain.models import Department, User
from app.repositories import departments as repo
from app.repositories import ip_whitelist as user_search_repo
from app.repositories import outbox as outbox_repo

NAME_MAX_LENGTH = 64
DEPARTMENT_STATUSES = frozenset({UserStatus.ACTIVE.value, UserStatus.DISABLED.value})


@dataclass(frozen=True)
class DepartmentInput:
    name: str
    parent_id: uuid.UUID | None
    sort_order: int
    status: str = UserStatus.ACTIVE.value
    # 部门负责人，可以不填；可以不是这个部门的人。
    leader_id: uuid.UUID | None = None


def _invalid(message: str) -> ApiError:
    return ApiError(message, code=ErrorCode.VALIDATION_ERROR, http_status=422)


def _duplicate(name: str) -> ApiError:
    return ApiError(f"同一上级下已有「{name}」，换个名字", code=ErrorCode.DUPLICATE, http_status=409)


def _parents(rows: list[Department]) -> dict[uuid.UUID, uuid.UUID | None]:
    return tree.parent_map((row.id, row.parent_id) for row in rows)


def _leader_out(user: User | None) -> dict[str, str] | None:
    if user is None or user.status == UserStatus.DELETED:
        return None
    return {"id": str(user.id), "username": user.username, "display_name": user.display_name, "status": user.status}


def _leader_label(user: User | None) -> str:
    return f"{user.display_name}（{user.username}）" if user is not None else "（未设置）"


def _to_out(
    row: Department,
    parents: dict[uuid.UUID, uuid.UUID | None],
    names: dict[uuid.UUID, str],
    counts: dict[uuid.UUID, int],
    leaders: dict[uuid.UUID, User],
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "parent_id": str(row.parent_id) if row.parent_id else None,
        "name": row.name,
        "path": tree.path_names(parents, names, row.id),
        "leader": _leader_out(leaders.get(row.leader_id)) if row.leader_id else None,
        "sort_order": row.sort_order,
        "status": row.status,
        "user_count": counts.get(row.id, 0),
        "version": row.version,
        "created_at": format_beijing(row.created_at),
        "updated_at": format_beijing(row.updated_at),
    }


async def list_departments(session: AsyncSession) -> dict[str, Any]:
    """整棵树平铺返回（按排序），前端按 parent_id 拼树。user_count 只数直属的人。"""

    rows = await repo.list_all(session)
    parents = _parents(rows)
    names = {row.id: row.name for row in rows}
    counts = await repo.live_user_counts(session)
    leaders = await repo.users_by_ids(session, (row.leader_id for row in rows if row.leader_id))
    return {"items": [_to_out(row, parents, names, counts, leaders) for row in rows]}


async def leader_options(session: AsyncSession, keyword: str) -> list[dict[str, str]]:
    """选负责人：按账号或姓名搜启用的账号。"""

    return [
        {"id": str(user.id), "username": user.username, "display_name": user.display_name, "status": user.status}
        for user in await user_search_repo.search_users(session, keyword)
    ]


async def options(session: AsyncSession) -> list[dict[str, Any]]:
    """用户管理里选部门、按部门筛选用：只要名称、路径和状态，不要人数。停用的也给，页面置灰。"""

    rows = await repo.list_all(session)
    parents = _parents(rows)
    names = {row.id: row.name for row in rows}
    return [
        {
            "id": str(row.id),
            "parent_id": str(row.parent_id) if row.parent_id else None,
            "name": row.name,
            "path": tree.path_names(parents, names, row.id),
            "status": row.status,
        }
        for row in rows
    ]


def _clean(data: DepartmentInput) -> DepartmentInput:
    name = data.name.strip()
    if not name:
        raise _invalid("请填写部门名称")
    if len(name) > NAME_MAX_LENGTH:
        raise _invalid(f"部门名称最多 {NAME_MAX_LENGTH} 个字")
    if data.status not in DEPARTMENT_STATUSES:
        raise _invalid("无效的部门状态")
    return replace(data, name=name)


async def _checked_leader(
    session: AsyncSession, leader_id: uuid.UUID | None, *, current: uuid.UUID | None
) -> User | None:
    """新选的负责人要是启用的账号；没改的（哪怕后来被停用了）照旧保存，不挡改别的字段。"""

    if leader_id is None:
        return None
    user = (await repo.users_by_ids(session, [leader_id])).get(leader_id)
    if user is None or user.status == UserStatus.DELETED:
        raise _invalid("所选负责人不存在或已删除，请重新选择")
    if leader_id != current and user.status != UserStatus.ACTIVE:
        raise _invalid(f"「{user.display_name}」已停用，不能设为负责人")
    return user


def _check_placement(rows: list[Department], data: DepartmentInput, *, self_id: uuid.UUID | None) -> None:
    by_id = {row.id: row for row in rows}
    parents = _parents(rows)
    if data.parent_id is not None:
        parent = by_id.get(data.parent_id)
        if parent is None:
            raise _invalid("上级部门不存在或已被删除，请重新选择")
        if self_id is not None and tree.would_cycle(parents, self_id, data.parent_id):
            raise _invalid("不能把部门挪到它自己或它的下级部门下面")
        height = tree.subtree_height(parents, self_id) if self_id is not None else 1
        if tree.depth(parents, data.parent_id) + height > tree.MAX_DEPTH:
            raise _invalid(f"部门最多 {tree.MAX_DEPTH} 层")
    clash = next(
        (row for row in rows if row.id != self_id and row.parent_id == data.parent_id and row.name == data.name),
        None,
    )
    if clash is not None:
        raise _duplicate(data.name)


async def _flush(session: AsyncSession, name: str) -> None:
    try:
        await session.flush()
    except IntegrityError as exc:
        raise _duplicate(name) from exc


def _audit_fields(row: Department | DepartmentInput, parent_name: str, leader: User | None) -> dict[str, str]:
    return {
        "name": row.name,
        "parent": parent_name or "（顶层）",
        "leader": _leader_label(leader),
        "sort_order": str(row.sort_order),
        "status": row.status,
    }


async def create_department(session: AsyncSession, *, actor: User, data: DepartmentInput) -> dict[str, Any]:
    clean = _clean(data)
    rows = await repo.lock_all(session)
    _check_placement(rows, clean, self_id=None)
    leader = await _checked_leader(session, clean.leader_id, current=None)
    now = utcnow()
    row = Department(
        id=uuid.uuid4(),
        parent_id=clean.parent_id,
        leader_id=clean.leader_id,
        name=clean.name,
        sort_order=clean.sort_order,
        status=clean.status,
        version=1,
        created_at=now,
        updated_at=now,
    )
    repo.add(session, row)
    await _flush(session, clean.name)
    rows.append(row)
    parents = _parents(rows)
    names = {item.id: item.name for item in rows}
    await outbox_repo.enqueue(
        session,
        event_type="iam.department.created",
        payload={
            "actor_id": str(actor.id),
            "target_id": str(row.id),
            **_audit_fields(clean, names.get(clean.parent_id, "") if clean.parent_id else "", leader),
            "outcome": "success",
        },
    )
    return _to_out(row, parents, names, {}, {leader.id: leader} if leader else {})


async def update_department(
    session: AsyncSession, *, actor: User, department_id: uuid.UUID, data: DepartmentInput, version: int
) -> dict[str, Any]:
    clean = _clean(data)
    rows = await repo.lock_all(session)
    row = next((item for item in rows if item.id == department_id), None)
    if row is None:
        raise NotFoundError("这个部门不存在或已被删除")
    if row.version != version:
        raise VersionConflictError()
    _check_placement(rows, clean, self_id=row.id)
    leader = await _checked_leader(session, clean.leader_id, current=row.leader_id)
    old_leader = (await repo.users_by_ids(session, [row.leader_id])).get(row.leader_id) if row.leader_id else None
    names = {item.id: item.name for item in rows}
    before = _audit_fields(row, names.get(row.parent_id, "") if row.parent_id else "", old_leader)
    row.leader_id = clean.leader_id
    row.name = clean.name
    row.parent_id = clean.parent_id
    row.sort_order = clean.sort_order
    row.status = clean.status
    row.version += 1
    row.updated_at = utcnow()
    await _flush(session, clean.name)
    names[row.id] = row.name
    after = _audit_fields(row, names.get(row.parent_id, "") if row.parent_id else "", leader)
    changes = {key: {"before": before[key], "after": after[key]} for key in after if before[key] != after[key]}
    await outbox_repo.enqueue(
        session,
        event_type="iam.department.updated",
        payload={
            "actor_id": str(actor.id),
            "target_id": str(row.id),
            "name": row.name,
            "changes": changes,
            "outcome": "success",
        },
    )
    counts = await repo.live_user_counts(session)
    return _to_out(row, _parents(rows), names, counts, {leader.id: leader} if leader else {})


async def delete_department(session: AsyncSession, *, actor: User, department_id: uuid.UUID) -> None:
    """只删空部门：有下级部门或还有人的要先挪走，免得一删就有人「没了部门」自己还不知道。"""

    rows = await repo.lock_all(session)
    row = next((item for item in rows if item.id == department_id), None)
    if row is None:
        raise NotFoundError("这个部门不存在或已被删除")
    if any(item.parent_id == row.id for item in rows):
        raise _invalid(f"「{row.name}」下面还有部门，先把它们挪走或删掉")
    if await repo.has_live_users(session, row.id):
        raise _invalid(f"「{row.name}」里还有人，先在用户管理里把他们调到别的部门")
    names = {item.id: item.name for item in rows}
    leader = (await repo.users_by_ids(session, [row.leader_id])).get(row.leader_id) if row.leader_id else None
    fields = _audit_fields(row, names.get(row.parent_id, "") if row.parent_id else "", leader)
    await repo.remove(session, row)
    await outbox_repo.enqueue(
        session,
        event_type="iam.department.deleted",
        payload={"actor_id": str(actor.id), "target_id": str(department_id), **fields, "outcome": "success"},
    )


# ---------- 给用户管理用 ----------


async def require_assignable(session: AsyncSession, department_id: uuid.UUID) -> Department:
    """把人放进这个部门之前：部门要存在且启用。"""

    row = await repo.get(session, department_id)
    if row is None:
        raise _invalid("所选部门不存在或已被删除，请重新选择")
    if row.status != UserStatus.ACTIVE:
        raise _invalid(f"「{row.name}」已停用，不能再把人放进去")
    return row


async def checked_id(session: AsyncSession, department_id: uuid.UUID | None) -> uuid.UUID | None:
    """建人、改人时的部门：None 表示未分配，不查库；否则要求部门存在且启用。"""

    if department_id is not None:
        await require_assignable(session, department_id)
    return department_id


async def with_department(session: AsyncSession, user: User) -> dict[str, object]:
    """用户的公开字段，加上部门完整路径 department_name（没分配是空串）。"""

    payload = user_public(user)
    labels = await labels_for(session, [user.department_id])
    payload["department_name"] = labels.get(user.department_id, "") if user.department_id else ""
    return payload


async def audit_label(session: AsyncSession, department_id: uuid.UUID | None) -> str:
    """审计里记部门名称而不是 id，操作日志一眼看出从哪调到哪。"""

    if department_id is None:
        return "未分配"
    return (await labels_for(session, [department_id])).get(department_id, str(department_id))


async def names_for_users(session: AsyncSession, user_ids: Iterable[str | uuid.UUID]) -> dict[str, str]:
    """{用户 id: 部门完整路径}，给在线用户、操作日志用。非法 id、没分配部门的人不在结果里。"""

    wanted: list[uuid.UUID] = []
    for raw in user_ids:
        try:
            wanted.append(raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw)))
        except ValueError:
            continue
    by_user = await repo.user_departments(session, list(dict.fromkeys(wanted)))
    labels = await labels_for(session, by_user.values())
    return {str(user_id): labels[dept_id] for user_id, dept_id in by_user.items() if dept_id in labels}


async def import_refs(session: AsyncSession) -> list[tree.DepartmentRef]:
    """用户导入对「部门」列用：全部部门的名称、完整路径和是否启用，一次查完。"""

    rows = await repo.list_all(session)
    parents = _parents(rows)
    names = {row.id: row.name for row in rows}
    return [
        tree.DepartmentRef(
            id=row.id,
            path=tree.path_names(parents, names, row.id),
            name=row.name,
            active=row.status == UserStatus.ACTIVE,
        )
        for row in rows
    ]


async def resolve_filters(session: AsyncSession, filters: UserFilters) -> UserFilters:
    """用户列表按部门筛：选上级部门时连下级部门的人一起出来（常见后台的习惯）。

    列表、计数、导出查询前都要先过这一步，否则选了部门不生效。非法 id 当作匹配不到，不报错。
    """

    values = filter_values(filters.department_id)
    if not values:
        return replace(filters, department_scope=None)
    picked: list[uuid.UUID] = []
    for value in values:
        if value == tree.NO_DEPARTMENT:
            continue
        try:
            picked.append(uuid.UUID(value))
        except ValueError:
            continue
    ids: set[uuid.UUID] = set()
    if picked:
        rows = await repo.list_all(session)
        ids = tree.descendants(_parents(rows), picked)
    scope = DepartmentScope(ids=frozenset(ids), include_none=tree.NO_DEPARTMENT in values)
    return replace(filters, department_scope=scope)


async def labels_for(session: AsyncSession, department_ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    """这些部门的完整路径（如「研究中心 / 行业研究部」），给用户列表、详情和审计用。"""

    wanted = {item for item in department_ids if item is not None}
    if not wanted:
        return {}
    rows = await repo.list_all(session)
    parents = _parents(rows)
    names = {row.id: row.name for row in rows}
    return {dept_id: tree.path_names(parents, names, dept_id) for dept_id in wanted if dept_id in names}
