"""用户的实际权限：多个角色和单独授权叠加后，每个模块最终能做什么、来自哪里。只读。"""

from __future__ import annotations

import uuid

from platform_common.errors import NotFoundError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.authorization import max_level
from app.domain.enums import UserStatus
from app.domain.resource_groups import group_name
from app.repositories import resources as resource_repo
from app.repositories import user_grants as grant_repo
from app.repositories import users as user_repo


async def effective_permissions(session: AsyncSession, user_id: uuid.UUID) -> dict[str, object]:
    """用户在每个模块上的最终权限，以及来自哪些角色或单独授权。停用角色列出但不计入。"""

    user = await user_repo.get_user_by_id(session, user_id)
    if user is None or user.status == UserStatus.DELETED:
        raise NotFoundError("用户不存在")
    grouped: dict[str, list[dict[str, object]]] = {}
    for code, level, role in await user_repo.list_user_grant_sources(session, user.id):
        grouped.setdefault(code, []).append(
            {"role_id": str(role.id), "role_name": role.name, "level": level, "active": role.status == "active"}
        )
    for code, level in await grant_repo.list_for_user(session, user.id):
        grouped.setdefault(code, []).append({"role_id": None, "role_name": "单独授权", "level": level, "active": True})
    # 带上模块中文名和所属分组：只有用户管理权限的人拿不到资源树，也要能看懂。
    resources = await resource_repo.list_all_resources(session)
    by_id = {item.id: item for item in resources}
    by_code = {item.code: item for item in resources}
    items = []
    for code, sources in grouped.items():
        effective = max_level(str(item["level"]) for item in sources if item["active"])
        resource = by_code.get(code)
        items.append(
            {
                "resource_code": code,
                "resource_name": resource.name if resource else code,
                "group_name": group_name(code, resource, by_id),
                "level": effective or "NONE",
                "sources": sources,
            }
        )
    return {"account_active": user.status == UserStatus.ACTIVE, "items": items}
