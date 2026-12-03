"""把旧系统导入的操作日志归到 IAM 账号上。

知识库的历史操作日志从旧系统导入时，操作人 ID 保留的是旧系统的用户 ID（雪花数字），
新平台上的日志写 IAM 账号 ID（UUID）。
统计的人员排行、活跃人数按操作人 ID 分组，同一个人就成了两个人。这里按姓名把旧 ID 对到唯一的 IAM 账号，再把日志改过去。

历史收藏导入时没给账号对照的，用户 ID 存成「legacy:旧系统账号」，本人在「我的收藏」里看不到。
旧账号和旧用户 ID 的对应来自导入用的快照（LegacyAccount），同一个人的收藏跟着他的日志归到同一个 IAM 账号；
快照里查不到的，旧 ID 就用「legacy:旧账号」本身，可以用 overrides 手工指定。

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
class LegacyAccount:
    """导入快照里收藏的主人：旧系统账号（收藏存成 legacy:账号）、旧用户 ID（日志里的操作人 ID）、姓名。"""

    account: str
    legacy_id: str
    name: str


@dataclass(frozen=True)
class RemapPlanRow:
    legacy_id: str
    names: tuple[str, ...]
    logs: int
    status: str
    target_id: str
    target_name: str
    reason: str
    favorites: int = 0
    # 这个旧 ID 名下收藏用的用户 ID（legacy:账号），改写收藏时按它们找
    favorite_users: tuple[str, ...] = ()


@dataclass(frozen=True)
class RemapCounts:
    logs: int = 0
    favorites: int = 0


def legacy_accounts(favorites: Iterable[Mapping[str, object]]) -> list[LegacyAccount]:
    """从导入快照的 favorites 里取（账号, 旧用户 ID, 姓名），每个账号一条。"""

    found: dict[str, LegacyAccount] = {}
    for item in favorites:
        account = str(item.get("account") or "").strip()
        legacy_id = str(item.get("legacy_user_id") or "").strip()
        if account and legacy_id and account not in found:
            found[account] = LegacyAccount(account, legacy_id, str(item.get("user_name") or "").strip())
    return list(found.values())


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
    favorites: Iterable[repo.FavoriteCount] = (),
    accounts: Iterable[LegacyAccount] = (),
    iam_users: Iterable[IamUser] | None = None,
    overrides: Mapping[str, str] | None = None,
) -> list[RemapPlanRow]:
    rows = list(counts)
    legacy_names: dict[str, set[str]] = defaultdict(set)
    legacy_logs: dict[str, int] = defaultdict(int)
    legacy_favs: dict[str, int] = defaultdict(int)
    favorite_users: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if is_platform_id(row.actor_id):
            continue
        if row.actor_name:
            legacy_names[row.actor_id].add(row.actor_name)
        legacy_logs[row.actor_id] += row.logs
    by_account = {item.account: item for item in accounts}
    for fav in favorites:
        if not fav.user_id.startswith(repo.LEGACY_FAVORITE_PREFIX):
            continue
        owner = by_account.get(fav.user_id.removeprefix(repo.LEGACY_FAVORITE_PREFIX))
        legacy_id = owner.legacy_id if owner else fav.user_id
        if owner and owner.name:
            legacy_names[legacy_id].add(owner.name)
        legacy_favs[legacy_id] += fav.favorites
        favorite_users[legacy_id].add(fav.user_id)
        legacy_logs.setdefault(legacy_id, 0)

    pairs = (
        [(u.id, u.display_name) for u in iam_users]
        if iam_users is not None
        else [(r.actor_id, r.actor_name) for r in rows if is_platform_id(r.actor_id)]
    )
    ids_by_name, name_by_id = _name_index(pairs)

    manual = dict(overrides or {})
    plan: list[RemapPlanRow] = []
    for legacy_id in sorted(legacy_logs, key=lambda k: (-(legacy_logs[k] + legacy_favs[k]), k)):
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
                favorites=legacy_favs.get(legacy_id, 0),
                favorite_users=tuple(sorted(favorite_users.get(legacy_id, set()))),
            )
        )
    return plan


async def remap_legacy_actors(
    session: AsyncSession,
    *,
    apply: bool,
    accounts: Iterable[LegacyAccount] = (),
    iam_users: Iterable[IamUser] | None = None,
    overrides: Mapping[str, str] | None = None,
) -> tuple[list[RemapPlanRow], RemapCounts]:
    """生成对照表；apply 时按表改写日志和收藏（调用方负责提交）。返回（对照表, 改写行数）。"""

    plan = plan_remap(
        await repo.actor_log_counts(session),
        favorites=await repo.legacy_favorite_counts(session),
        accounts=accounts,
        iam_users=iam_users,
        overrides=overrides,
    )
    logs = favorites = 0
    if apply:
        for item in plan:
            if item.status != STATUS_MAP:
                continue
            if item.logs:
                logs += await repo.reassign_actor(session, old_id=item.legacy_id, new_id=item.target_id)
            for user_id in item.favorite_users:
                favorites += await repo.reassign_favorites(session, old_user_id=user_id, new_user_id=item.target_id)
    return plan, RemapCounts(logs=logs, favorites=favorites)
