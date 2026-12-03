"""把旧系统导入的操作日志归到 IAM 账号上。

知识库的历史操作日志从旧系统导入时，操作人 ID 保留的是旧系统的用户 ID（雪花数字），
新平台上的日志写 IAM 账号 ID（UUID）。
统计的人员排行、活跃人数按操作人 ID 分组，同一个人就成了两个人。这里按姓名把旧 ID 对到唯一的 IAM 账号，再把日志改过去。

姓名的来源：给了 IAM 账号名单（id + 显示名）就用名单，没给就用新平台日志里出现过的（UUID, 姓名）。
同名账号不止一个、找不到同名账号、一个旧 ID 下有几个不同姓名的都不自动改，用 overrides（旧 ID → IAM ID）手工指定。
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.statistics.repositories import legacy_actors as repo

STATUS_MAP = "改写"
STATUS_SKIP = "跳过"


@dataclass(frozen=True)
class IamUser:
    id: str
    display_name: str


@dataclass(frozen=True)
class RemapPlanRow:
    legacy_id: str
    names: tuple[str, ...]
    logs: int
    status: str
    target_id: str
    target_name: str
    reason: str


def is_platform_id(actor_id: str) -> bool:
    """新平台写的操作人 ID 是 IAM 账号的 UUID；其余（旧系统雪花 ID、legacy 占位）都算旧 ID。"""

    try:
        uuid.UUID(actor_id)
    except ValueError:
        return False
    return True


def _normalize_uuid(value: str) -> str | None:
    try:
        return str(uuid.UUID(value.strip()))
    except ValueError:
        return None


def _decide_manual(raw: str, name_by_id: Mapping[str, str], has_roster: bool) -> tuple[str, str, str]:
    target = _normalize_uuid(raw)
    if target is None:
        return STATUS_SKIP, f"手工指定的 IAM ID 不是 UUID：{raw}", ""
    if has_roster and target not in name_by_id:
        return STATUS_SKIP, "手工指定的 IAM ID 不在账号名单里", ""
    return STATUS_MAP, "手工指定", target


def _decide_by_name(names: tuple[str, ...], ids_by_name: Mapping[str, set[str]]) -> tuple[str, str, str]:
    if len(names) != 1:
        reason = "没有姓名" if not names else "同一个旧 ID 下有几个不同姓名，请手工指定"
        return STATUS_SKIP, reason, ""
    candidates = ids_by_name.get(names[0], set())
    if not candidates:
        return STATUS_SKIP, "找不到同名的 IAM 账号", ""
    if len(candidates) > 1:
        return STATUS_SKIP, f"同名账号有 {len(candidates)} 个，请手工指定", ""
    return STATUS_MAP, "按姓名对上", next(iter(candidates))


def _name_index(pairs: Iterable[tuple[str, str]]) -> tuple[dict[str, set[str]], dict[str, str]]:
    """（IAM ID, 姓名）→ 姓名对应的 ID 集合、ID 对应的姓名。"""

    ids_by_name: dict[str, set[str]] = defaultdict(set)
    name_by_id: dict[str, str] = {}
    for raw_id, raw_name in pairs:
        uid, name = _normalize_uuid(raw_id), raw_name.strip()
        if uid and name:
            ids_by_name[name].add(uid)
            name_by_id.setdefault(uid, name)
    return ids_by_name, name_by_id


def plan_remap(
    counts: Iterable[repo.ActorLogCount],
    *,
    iam_users: Iterable[IamUser] | None = None,
    overrides: Mapping[str, str] | None = None,
) -> list[RemapPlanRow]:
    rows = list(counts)
    legacy_names: dict[str, set[str]] = defaultdict(set)
    legacy_logs: dict[str, int] = defaultdict(int)
    for row in rows:
        if is_platform_id(row.actor_id):
            continue
        if row.actor_name:
            legacy_names[row.actor_id].add(row.actor_name)
        legacy_logs[row.actor_id] += row.logs

    pairs = (
        [(u.id, u.display_name) for u in iam_users]
        if iam_users is not None
        else [(r.actor_id, r.actor_name) for r in rows if is_platform_id(r.actor_id)]
    )
    ids_by_name, name_by_id = _name_index(pairs)

    manual = dict(overrides or {})
    plan: list[RemapPlanRow] = []
    for legacy_id in sorted(legacy_logs, key=lambda k: (-legacy_logs[k], k)):
        names = tuple(sorted(legacy_names.get(legacy_id, set())))
        if legacy_id in manual:
            status, reason, target = _decide_manual(manual[legacy_id], name_by_id, iam_users is not None)
        else:
            status, reason, target = _decide_by_name(names, ids_by_name)
        plan.append(
            RemapPlanRow(
                legacy_id=legacy_id,
                names=names,
                logs=legacy_logs[legacy_id],
                status=status,
                target_id=target,
                target_name=name_by_id.get(target, ""),
                reason=reason,
            )
        )
    return plan


async def remap_legacy_actors(
    session: AsyncSession,
    *,
    apply: bool,
    iam_users: Iterable[IamUser] | None = None,
    overrides: Mapping[str, str] | None = None,
) -> tuple[list[RemapPlanRow], int]:
    """生成对照表；apply 时按表改写日志（调用方负责提交）。返回（对照表, 改写行数）。"""

    plan = plan_remap(await repo.actor_log_counts(session), iam_users=iam_users, overrides=overrides)
    changed = 0
    if apply:
        for item in plan:
            if item.status == STATUS_MAP:
                changed += await repo.reassign_actor(session, old_id=item.legacy_id, new_id=item.target_id)
    return plan, changed
