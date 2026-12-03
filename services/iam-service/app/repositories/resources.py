from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import ColumnElement, CompoundSelect, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.authorization import max_level
from app.domain.enums import NodeType, RoleStatus, UserStatus
from app.domain.models import MenuItem, Resource, ResourceAction, Role, RoleGrant, User, UserGrant, UserRole


async def get_resource_by_code(session: AsyncSession, code: str) -> Resource | None:
    result = await session.execute(select(Resource).where(Resource.code == code))
    return result.scalar_one_or_none()


async def list_all_resources(session: AsyncSession) -> list[Resource]:
    result = await session.execute(select(Resource).order_by(Resource.sort_order, Resource.code))
    return list(result.scalars().all())


async def list_all_actions(session: AsyncSession) -> list[ResourceAction]:
    result = await session.execute(select(ResourceAction))
    return list(result.scalars().all())


async def list_all_menus(session: AsyncSession) -> list[MenuItem]:
    result = await session.execute(select(MenuItem).order_by(MenuItem.sort_order))
    return list(result.scalars().all())


# 已发布的叶子模块：菜单、「我的权限」、按人批量判断都只认它们。authorize 单查一个模块时由调用方按资源目录先判断。
_LIVE_RESOURCE = and_(Resource.published.is_(True), Resource.node_type == NodeType.RESOURCE)


def grant_levels(
    user_ids: Sequence[uuid.UUID], resources: ColumnElement[bool]
) -> CompoundSelect[tuple[uuid.UUID, str, str]]:
    """「有效权限 = 启用角色 + 单独授权」的唯一写法：两路 union all 成 (用户, 模块编码, 档位)，调用方按模块取最高。

    下面几个查询只传「哪些人」「哪些模块」，口径都在这里：改了这里，鉴权、菜单、用户列表、数据范围一起变。
    """

    by_role = (
        select(UserRole.user_id, Resource.code, RoleGrant.level)
        .join(RoleGrant, RoleGrant.resource_id == Resource.id)
        .join(Role, Role.id == RoleGrant.role_id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id.in_(user_ids), Role.status == RoleStatus.ACTIVE, resources)
    )
    direct = (
        select(UserGrant.user_id, Resource.code, UserGrant.level)
        .join(UserGrant, UserGrant.resource_id == Resource.id)
        .where(UserGrant.user_id.in_(user_ids), resources)
    )
    return by_role.union_all(direct)


async def _levels_by_user(
    session: AsyncSession, user_ids: Sequence[uuid.UUID], resources: ColumnElement[bool]
) -> dict[uuid.UUID, dict[str, str]]:
    grouped: dict[uuid.UUID, dict[str, list[str]]] = {}
    for user_id, code, level in (await session.execute(grant_levels(user_ids, resources))).all():
        grouped.setdefault(user_id, {}).setdefault(code, []).append(level)
    return {
        user_id: {code: chosen for code, levels in by_code.items() if (chosen := max_level(levels))}
        for user_id, by_code in grouped.items()
    }


async def _max_over(session: AsyncSession, user_id: uuid.UUID, resources: ColumnElement[bool]) -> str | None:
    result = await session.execute(grant_levels([user_id], resources))
    return max_level(level for _user, _code, level in result.all())


async def effective_level(session: AsyncSession, user_id: uuid.UUID, resource_id: uuid.UUID) -> str | None:
    """这个人在一个模块上的最高授权，一条查询。

    鉴权每次都调，只查这一个模块。模块是否已发布、是不是叶子由调用方按资源目录先判断。
    每次现查，撤销角色或授权下一次判定就生效。
    """

    return await _max_over(session, user_id, Resource.id == resource_id)


async def max_effective_level(
    session: AsyncSession, user_id: uuid.UUID, resource_ids: Sequence[uuid.UUID]
) -> str | None:
    """这个人在一组模块上的最高授权，一条查询。"""

    if not resource_ids:
        return None
    return await _max_over(session, user_id, Resource.id.in_(resource_ids))


async def list_effective_levels(session: AsyncSession, user_id: uuid.UUID) -> dict[str, str]:
    """这个人在已发布叶子模块上各自的最高授权（菜单、「我的权限」）。每次判定读取当前权威状态。"""

    return (await list_effective_levels_for_users(session, [user_id])).get(user_id, {})


async def list_effective_levels_for_users(
    session: AsyncSession, user_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, str]]:
    """一批人各自的生效授权，一次查询：用户列表每行判断能不能管，不逐人查。"""

    if not user_ids:
        return {}
    return await _levels_by_user(session, user_ids, _LIVE_RESOURCE)


async def list_effective_levels_by_prefixes(
    session: AsyncSession,
    user_id: uuid.UUID,
    prefixes: list[str],
) -> dict[str, str]:
    """按编码前缀一次查询用户在多个数据范围维度上的生效授权档位。"""

    cleaned = [p.strip() for p in prefixes if p.strip()]
    if not cleaned:
        return {}
    prefix_filter = or_(*(Resource.code.startswith(p) for p in cleaned))
    return (await _levels_by_user(session, [user_id], and_(_LIVE_RESOURCE, prefix_filter))).get(user_id, {})


async def list_resource_grant_sources(
    session: AsyncSession, resource_ids: Sequence[uuid.UUID]
) -> list[tuple[uuid.UUID, User, str, Role | None]]:
    """按资源 ID 反查所有未删除账号的有效授权来源（启用角色 + 单独直配）。"""

    if not resource_ids:
        return []
    role_rows = (
        await session.execute(
            select(RoleGrant.resource_id, User, RoleGrant.level, Role)
            .join(Role, Role.id == RoleGrant.role_id)
            .join(UserRole, UserRole.role_id == Role.id)
            .join(User, User.id == UserRole.user_id)
            .where(
                RoleGrant.resource_id.in_(resource_ids),
                Role.status == RoleStatus.ACTIVE,
                User.status != UserStatus.DELETED,
            )
            .order_by(User.username, Role.is_builtin.desc(), Role.name)
        )
    ).all()
    direct_rows = (
        await session.execute(
            select(UserGrant.resource_id, User, UserGrant.level)
            .join(User, User.id == UserGrant.user_id)
            .where(UserGrant.resource_id.in_(resource_ids), User.status != UserStatus.DELETED)
            .order_by(User.username)
        )
    ).all()
    out: list[tuple[uuid.UUID, User, str, Role | None]] = [
        (res_id, user, str(level), role) for res_id, user, level, role in role_rows
    ]
    out.extend((res_id, user, str(level), None) for res_id, user, level in direct_rows)
    return out
