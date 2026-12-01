"""权限判定纯函数。不访问数据库，便于单测。"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from enum import StrEnum

from app.domain.enums import GrantLevel, UserStatus

# 能力位：查看 1、导出 2、管理 4。任何档位都含查看；导出和管理互不包含，合并时按位或。
CAP_READ, CAP_EXPORT, CAP_MANAGE = 1, 2, 4
LEVEL_BITS: dict[str | None, int] = {
    None: 0,
    "NONE": 0,
    GrantLevel.READ: CAP_READ,
    GrantLevel.EXPORT: CAP_READ | CAP_EXPORT,
    GrantLevel.MANAGE: CAP_READ | CAP_MANAGE,
    GrantLevel.FULL: CAP_READ | CAP_EXPORT | CAP_MANAGE,
}
# 角色、单独授权可写入的档位（NONE 表示不授权，不落库）。
GRANTABLE_LEVELS = frozenset({GrantLevel.READ, GrantLevel.EXPORT, GrantLevel.MANAGE, GrantLevel.FULL})
_LEVEL_BY_BITS: dict[int, str] = {bits: str(level) for level, bits in LEVEL_BITS.items() if level}
SYSTEM_PERMISSIONS_CODE = "system.permissions"


class AuthzDecision(StrEnum):
    ALLOW = "allow"
    DENY_UNPUBLISHED = "deny_unpublished"
    DENY_UNKNOWN = "deny_unknown"
    DENY_LEVEL = "deny_level"
    DENY_ACCOUNT = "deny_account"


def level_bits(level: str | None) -> int:
    return LEVEL_BITS.get(level, 0)


def level_from_bits(bits: int) -> str | None:
    """能力位换回档位名；单有导出或管理位的也补上查看（任何档位都含查看）。"""

    if not bits:
        return None
    return _LEVEL_BY_BITS[(bits | CAP_READ) & (CAP_READ | CAP_EXPORT | CAP_MANAGE)]


def max_level(levels: Iterable[str | None]) -> str | None:
    """多个启用角色 / 单独授权合并成最终档位：能力取并集（EXPORT + MANAGE = FULL）。NONE/缺席不抵消其他来源。"""

    bits = 0
    for level in levels:
        bits |= level_bits(level)
    return level_from_bits(bits)


def level_satisfies(effective: str | None, required: str) -> bool:
    """有效档位是否具备所需档位的全部能力。未知的所需档位一律不满足。"""

    need = LEVEL_BITS.get(required)
    if not need:
        return False
    return level_bits(effective) & need == need


def levels_dominated(actor_levels: dict[str, str], target_levels: dict[str, str]) -> bool:
    """判断操作人权限是否覆盖目标账号的全部资源档位（每个模块上目标有的能力操作人都有）。"""

    for res_code, target_lvl in target_levels.items():
        target_bits = level_bits(target_lvl)
        if target_bits and level_bits(actor_levels.get(res_code)) & target_bits != target_bits:
            return False
    return True


def evaluate_authorization(
    *,
    account_active: bool,
    resource_published: bool | None,
    action_required_level: str | None,
    effective_level: str | None,
) -> AuthzDecision:
    """未知资源/未知动作/未发布一律拒绝，包括超级管理员。"""

    if not account_active:
        return AuthzDecision.DENY_ACCOUNT
    if resource_published is None:
        return AuthzDecision.DENY_UNKNOWN
    if not resource_published:
        return AuthzDecision.DENY_UNPUBLISHED
    if action_required_level is None:
        return AuthzDecision.DENY_UNKNOWN
    if not level_satisfies(effective_level, action_required_level):
        return AuthzDecision.DENY_LEVEL
    return AuthzDecision.ALLOW


def remaining_loginable_superadmins(
    records: Sequence[tuple[uuid.UUID, str]],
    *,
    target_id: uuid.UUID,
    target_new_status: str | None = None,
    remove_role: bool = False,
) -> int:
    """计算变更后仍可登录的超级管理员数量。并发保护由调用方加锁。"""

    count = 0
    for user_id, status in records:
        if user_id == target_id and remove_role:
            continue
        effective_status = target_new_status if user_id == target_id and target_new_status is not None else status
        if effective_status == UserStatus.ACTIVE:
            count += 1
    return count
