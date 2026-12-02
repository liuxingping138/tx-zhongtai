"""部门负责人：选人、校验、显示。负责人可以不填，可以不是这个部门的人；不参与权限判定。"""

from __future__ import annotations

import uuid

from platform_common.errors import ApiError, ErrorCode
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import UserStatus
from app.domain.models import User
from app.repositories import departments as repo
from app.repositories import ip_whitelist as user_search_repo


def _invalid(message: str) -> ApiError:
    return ApiError(message, code=ErrorCode.VALIDATION_ERROR, http_status=422)


def leader_out(user: User | None) -> dict[str, str] | None:
    if user is None or user.status == UserStatus.DELETED:
        return None
    return {"id": str(user.id), "username": user.username, "display_name": user.display_name, "status": user.status}


def leader_label(user: User | None) -> str:
    return f"{user.display_name}（{user.username}）" if user is not None else "（未设置）"


async def checked_leader(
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


async def leader_options(session: AsyncSession, keyword: str) -> list[dict[str, str]]:
    """选负责人：按账号或姓名搜启用的账号。"""

    return [
        {"id": str(user.id), "username": user.username, "display_name": user.display_name, "status": user.status}
        for user in await user_search_repo.search_users(session, keyword)
    ]
