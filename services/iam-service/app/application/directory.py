"""内部用户目录查询：供平台概览聚合全员活跃率、角色标签与实时会话数。"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from platform_common.clock import utcnow
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.catalog import SUPERADMIN_ROLE_CODE
from app.domain.enums import RoleStatus
from app.repositories import sessions as sessions_repo
from app.repositories import users as users_repo


async def list_user_directory(session: AsyncSession) -> list[dict[str, Any]]:
    now = utcnow()
    users = await users_repo.list_all_live_users(session)
    if not users:
        return []

    roles_map = await users_repo.roles_for_users(session, [u.id for u in users])
    active_sessions = await sessions_repo.list_active_sessions(session, now=now)

    session_counts: Counter[uuid.UUID] = Counter()
    latest_seen: dict[uuid.UUID, datetime] = {}
    for sess, user in active_sessions:
        session_counts[user.id] += 1
        prev = latest_seen.get(user.id)
        if prev is None or sess.last_seen_at > prev:
            latest_seen[user.id] = sess.last_seen_at

    items: list[dict[str, Any]] = []
    for user in users:
        active_roles = [r for r in roles_map.get(user.id, []) if r.status == RoleStatus.ACTIVE]
        role_items = [{"code": r.code, "name": r.name} for r in active_roles]
        is_admin = any(r.is_builtin and r.code == SUPERADMIN_ROLE_CODE for r in active_roles)
        seen_at = latest_seen.get(user.id)
        items.append(
            {
                "id": str(user.id),
                "username": user.username,
                "display_name": user.display_name,
                "status": str(user.status),
                "roles": role_items,
                "is_admin": is_admin,
                "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
                "last_seen_at": seen_at.isoformat() if seen_at else None,
                "active_sessions": session_counts.get(user.id, 0),
            }
        )
    return items
