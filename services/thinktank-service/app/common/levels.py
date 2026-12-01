"""IAM 授权档位的能力视图，各库共用。

档位按能力位算，和 IAM `domain/authorization.LEVEL_BITS` 一致：查看 1、导出 2、管理 4，导出和管理互不包含。
MANAGE = 查看 + 管理（不能导出），FULL = 查看 + 导出 + 管理。
"""

from __future__ import annotations

LEVEL_BITS: dict[str, int] = {"NONE": 0, "READ": 1, "EXPORT": 3, "MANAGE": 5, "FULL": 7}
_LEVEL_BY_BITS: dict[int, str] = {bits: level for level, bits in LEVEL_BITS.items()}
READ_LEVELS = frozenset({"READ", "EXPORT", "MANAGE", "FULL"})
EXPORT_LEVELS = frozenset({"EXPORT", "FULL"})
EDIT_LEVELS = frozenset({"MANAGE", "FULL"})


def cap_level(level: str, cap: str | None) -> str:
    """按 cap 封顶：两边能力取交集（cap MANAGE、level EXPORT → READ；cap MANAGE、level FULL → MANAGE）。

    cap 为空或不认识时不封顶。
    """

    if not cap or cap not in LEVEL_BITS:
        return level
    return _LEVEL_BY_BITS[LEVEL_BITS.get(level, 0) & LEVEL_BITS[cap]]
