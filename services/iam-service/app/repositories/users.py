from __future__ import annotations

import uuid
from collections.abc import Collection
from typing import Any

from platform_common.clock import utcnow
from platform_common.filters import contains_ilike, filter_values
from sqlalchemy import delete, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.catalog import SUPERADMIN_ROLE_CODE
from app.domain.enums import NodeType, RoleStatus, UserStatus
from app.domain.filters import UserFilters
from app.domain.models import Resource, Role, RoleGrant, User, UserRole

# 角色筛选里的特殊值：还没分配任何角色的账号。和真实角色 id 一起选时取「或」。
NO_ROLE = "none"


async def get_user_by_username(session: AsyncSession, username: str) -> User | None:
    result = await session.execute(select(User).where(User.username == username, User.status != UserStatus.DELETED))
    return result.scalar_one_or_none()


async def existing_usernames(session: AsyncSession, usernames: Collection[str]) -> set[str]:
    """批量检查哪些用户名已被未删除账号占用，避免批量导入逐行 SELECT。"""

    wanted = list(dict.fromkeys(usernames))
    if not wanted:
        return set()
    result = await session.execute(
        select(User.username).where(User.username.in_(wanted), User.status != UserStatus.DELETED)
    )
    return set(result.scalars().all())


async def get_user_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def get_user_for_update(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    result = await session.execute(select(User).where(User.id == user_id).with_for_update())
    return result.scalar_one_or_none()


def _apply_user_filters(stmt: Any, filters: UserFilters) -> Any:
    raw_roles = filter_values(filters.role_id)
    if raw_roles:
        # 选了多个角色是「或」：拥有其中任一角色即命中。非法 id 当作匹配不到，不报错。
        valid = [item for item in (_uuid_or_none(raw) for raw in raw_roles if raw != NO_ROLE) if item is not None]
        has_any_role = select(UserRole.user_id)
        clauses = []
        if valid:
            clauses.append(User.id.in_(has_any_role.where(UserRole.role_id.in_(valid))))
        if NO_ROLE in raw_roles:
            clauses.append(User.id.not_in(has_any_role))
        stmt = stmt.where(or_(*clauses)) if clauses else stmt.where(false())
    scope = filters.department_scope
    if scope is not None:
        dept_clauses = []
        if scope.ids:
            dept_clauses.append(User.department_id.in_(sorted(scope.ids)))
        if scope.include_none:
            dept_clauses.append(User.department_id.is_(None))
        stmt = stmt.where(or_(*dept_clauses)) if dept_clauses else stmt.where(false())
    names = filter_values(filters.username)
    if names:
        stmt = stmt.where(or_(*(contains_ilike(User.username, name) for name in names)))
    words = filter_values(filters.keyword)
    if words:
        searchable = (User.username, User.display_name, User.phone, User.email)
        stmt = stmt.where(or_(*(contains_ilike(column, word) for word in words for column in searchable)))
    # 已删除的账号不出现在列表里，筛选「禁用」也不会把它们带出来。
    stmt = stmt.where(User.status != UserStatus.DELETED)
    statuses = [item for item in filter_values(filters.status) if item != UserStatus.DELETED]
    if statuses:
        stmt = stmt.where(User.status.in_(statuses))
    return stmt


async def count_users(session: AsyncSession, filters: UserFilters) -> int:
    stmt = _apply_user_filters(select(func.count()).select_from(User), filters)
    return int((await session.execute(stmt)).scalar_one())


async def list_users(session: AsyncSession, filters: UserFilters, *, offset: int, limit: int, sort: str) -> list[User]:
    stmt = _apply_user_filters(select(User), filters)
    order = User.username.asc() if sort == "username" else User.created_at.desc()
    stmt = stmt.order_by(order)
    result = await session.execute(stmt.offset(offset).limit(limit))
    return list(result.scalars().all())


async def user_has_builtin_superadmin(session: AsyncSession, user_id: uuid.UUID) -> bool:
    stmt = (
        select(Role.id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == user_id,
            Role.is_builtin.is_(True),
            Role.code == SUPERADMIN_ROLE_CODE,
            Role.status == "active",
        )
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none() is not None


async def builtin_superadmin_ids(session: AsyncSession, user_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """这批人里谁是（启用的）内置超级管理员，口径同 user_has_builtin_superadmin，一条查询。"""

    if not user_ids:
        return set()
    result = await session.execute(
        select(UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.user_id.in_(user_ids),
            Role.is_builtin.is_(True),
            Role.code == SUPERADMIN_ROLE_CODE,
            Role.status == "active",
        )
    )
    return set(result.scalars().all())


async def clear_user_roles(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(delete(UserRole).where(UserRole.user_id == user_id))


async def lock_superadmin_users(session: AsyncSession) -> list[User]:
    # 先锁内置超级管理员角色行作序列化点，再按用户 ID 升序加锁，避免并发修改不同超管时死锁。
    await session.execute(
        select(Role.id).where(Role.code == SUPERADMIN_ROLE_CODE, Role.is_builtin.is_(True)).with_for_update()
    )
    stmt = (
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(Role.code == SUPERADMIN_ROLE_CODE, Role.is_builtin.is_(True))
        .order_by(User.id)
        .with_for_update(of=User)
    )
    result = await session.execute(stmt)
    return list(result.unique().scalars().all())


async def list_user_role_ids(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    result = await session.execute(select(UserRole.role_id).where(UserRole.user_id == user_id))
    return list(result.scalars().all())


async def list_user_role_names(session: AsyncSession, user_id: uuid.UUID) -> list[str]:
    result = await session.execute(
        select(Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id, Role.status == RoleStatus.ACTIVE)
        .order_by(Role.is_builtin.desc(), Role.name)
    )
    return list(result.scalars().all())


async def replace_user_roles(
    session: AsyncSession,
    user_id: uuid.UUID,
    role_ids: list[uuid.UUID],
    *,
    granted_by: uuid.UUID,
) -> None:
    existing = await session.execute(select(UserRole).where(UserRole.user_id == user_id))
    for link in existing.scalars().all():
        await session.delete(link)
    await session.flush()
    now = utcnow()
    for role_id in role_ids:
        session.add(UserRole(user_id=user_id, role_id=role_id, granted_by=granted_by, created_at=now))


def _uuid_or_none(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def list_all_live_users(session: AsyncSession) -> list[User]:
    """查询全部未删除账号，供内部概览服务关联员工名录与活跃率。"""

    result = await session.execute(
        select(User).where(User.status != UserStatus.DELETED).order_by(User.created_at.asc(), User.username.asc())
    )
    return list(result.scalars().all())


async def roles_for_users(session: AsyncSession, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[Role]]:
    """一次查出一页用户各自的角色，列表不必逐个请求详情。"""

    if not user_ids:
        return {}
    result = await session.execute(
        select(UserRole.user_id, Role)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id.in_(user_ids))
        .order_by(Role.is_builtin.desc(), Role.name)
    )
    out: dict[uuid.UUID, list[Role]] = {}
    for user_id, role in result.all():
        out.setdefault(user_id, []).append(role)
    return out


async def list_user_grant_sources(session: AsyncSession, user_id: uuid.UUID) -> list[tuple[str, str, Role]]:
    """用户每个角色在已发布模块上的授权，含停用角色（页面标明它不生效）。"""

    result = await session.execute(
        select(Resource.code, RoleGrant.level, Role)
        .join(RoleGrant, RoleGrant.resource_id == Resource.id)
        .join(Role, Role.id == RoleGrant.role_id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == user_id,
            Resource.published.is_(True),
            Resource.node_type == NodeType.RESOURCE,
        )
        .order_by(Resource.sort_order, Role.name)
    )
    return [(code, str(level), role) for code, level, role in result.all()]
