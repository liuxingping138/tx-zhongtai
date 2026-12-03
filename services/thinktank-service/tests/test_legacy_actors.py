"""旧系统操作人 ID 归到 IAM 账号：对照规则与命令行解析。"""

from __future__ import annotations

import uuid

import pytest

from app.cli.remap_legacy_actors import format_plan, load_iam_users, load_map
from app.statistics.application import legacy_actors as svc
from app.statistics.application.legacy_actors import (
    STATUS_MAP,
    STATUS_SKIP,
    IamUser,
    LegacyAccount,
    legacy_accounts,
    plan_remap,
)
from app.statistics.repositories import legacy_actors as repo
from app.statistics.repositories.legacy_actors import ActorLogCount, FavoriteCount

ZHAO = str(uuid.uuid4())
ZHUANG = str(uuid.uuid4())
WANG_A = str(uuid.uuid4())
WANG_B = str(uuid.uuid4())


def _by_id(plan: list[svc.RemapPlanRow]) -> dict[str, svc.RemapPlanRow]:
    return {p.legacy_id: p for p in plan}


def test_matches_legacy_ids_to_names_seen_in_platform_logs() -> None:
    counts = [
        ActorLogCount("1962807840376655874", "赵佳莹", 1423),
        ActorLogCount(ZHAO, "赵佳莹", 20),
        ActorLogCount("1962806774956331010", "庄正伟", 511),  # 新平台没用过，找不到
        ActorLogCount("1808757329305886722", "毕方普通用户", 5032),
        ActorLogCount("legacy", "历史用户", 3),
    ]
    plan = _by_id(plan_remap(counts))

    assert ZHAO not in plan  # 新平台的 ID 不进对照表
    assert plan["1962807840376655874"].status == STATUS_MAP
    assert plan["1962807840376655874"].target_id == ZHAO
    assert plan["1962806774956331010"].status == STATUS_SKIP
    assert plan["1808757329305886722"].status == STATUS_SKIP
    assert plan["legacy"].status == STATUS_SKIP
    # 按日志条数从多到少列
    assert plan_remap(counts)[0].legacy_id == "1808757329305886722"


def test_roster_covers_people_not_yet_active_and_refuses_ambiguous_names() -> None:
    counts = [
        ActorLogCount("1962806774956331010", "庄正伟", 511),
        ActorLogCount("1879828416136597506", "王传珍", 471),
        ActorLogCount("111", "甲", 1),
        ActorLogCount("111", "乙", 1),
    ]
    roster = [
        IamUser(ZHUANG, "庄正伟"),
        IamUser(WANG_A, "王传珍"),
        IamUser(WANG_B, " 王传珍 "),
        IamUser(str(uuid.uuid4()), "甲"),
    ]
    plan = _by_id(plan_remap(counts, iam_users=roster))

    assert plan["1962806774956331010"].target_id == ZHUANG
    assert plan["1962806774956331010"].target_name == "庄正伟"
    assert plan["1879828416136597506"].status == STATUS_SKIP
    assert "2 个" in plan["1879828416136597506"].reason
    assert plan["111"].status == STATUS_SKIP  # 一个旧 ID 两个姓名
    assert plan["111"].logs == 2


def test_manual_map_wins_and_is_validated() -> None:
    counts = [
        ActorLogCount("1879828416136597506", "王传珍", 471),
        ActorLogCount("1543837863788879871", "超管", 140),
        ActorLogCount("222", "某人", 1),
    ]
    roster = [IamUser(WANG_A, "王传珍"), IamUser(WANG_B, "王传珍")]
    plan = _by_id(
        plan_remap(
            counts,
            iam_users=roster,
            overrides={
                "1879828416136597506": WANG_B.upper(),
                "1543837863788879871": str(uuid.uuid4()),  # 不在名单里
                "222": "not-a-uuid",
            },
        )
    )

    assert plan["1879828416136597506"].status == STATUS_MAP
    assert plan["1879828416136597506"].target_id == WANG_B
    assert plan["1543837863788879871"].status == STATUS_SKIP
    assert plan["222"].status == STATUS_SKIP


async def test_apply_only_rewrites_mapped_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    counts = [
        ActorLogCount("1962807840376655874", "赵佳莹", 5),
        ActorLogCount(ZHAO, "赵佳莹", 1),
        ActorLogCount("1808757329305886722", "毕方普通用户", 9),
    ]
    calls: list[tuple[str, str]] = []

    async def fake_counts(_session: object) -> list[ActorLogCount]:
        return counts

    async def fake_reassign(_session: object, *, old_id: str, new_id: str) -> int:
        calls.append((old_id, new_id))
        return 5

    async def no_favorites(_session: object) -> list[FavoriteCount]:
        return []

    monkeypatch.setattr(repo, "actor_log_counts", fake_counts)
    monkeypatch.setattr(repo, "legacy_favorite_counts", no_favorites)
    monkeypatch.setattr(repo, "reassign_actor", fake_reassign)

    _, changed = await svc.remap_legacy_actors(object(), apply=False)  # type: ignore[arg-type]
    assert calls == [] and changed == svc.RemapCounts()

    _, changed = await svc.remap_legacy_actors(object(), apply=True)  # type: ignore[arg-type]
    assert calls == [("1962807840376655874", ZHAO)]
    assert changed == svc.RemapCounts(logs=5, favorites=0)


BIFANG = LegacyAccount("bifangUser", "1808757329305886722", "毕方普通用户")
LI = LegacyAccount("qingshen.l@telelands.com", "1967856380668841986", "李庆申")
LI_ID = str(uuid.uuid4())
BIFANG_ID = str(uuid.uuid4())


def test_favorites_follow_the_same_person_as_their_logs() -> None:
    """收藏存的是 legacy:旧账号，按快照对到旧用户 ID，和这个人的日志归到同一个 IAM 账号。"""

    plan = _by_id(
        plan_remap(
            [ActorLogCount(BIFANG.legacy_id, "毕方普通用户", 9)],
            favorites=[
                FavoriteCount("legacy:bifangUser", 8),
                FavoriteCount("legacy:qingshen.l@telelands.com", 8),  # 只有收藏、没有日志的人
                FavoriteCount("legacy:nobody", 1),  # 快照里没有
                FavoriteCount(BIFANG_ID, 3),  # 已经是 IAM 账号的不进对照表
            ],
            accounts=[BIFANG, LI],
            iam_users=[IamUser(BIFANG_ID, "毕方普通用户"), IamUser(LI_ID, "李庆申")],
        )
    )

    assert set(plan) == {BIFANG.legacy_id, LI.legacy_id, "legacy:nobody"}
    bifang = plan[BIFANG.legacy_id]
    assert (bifang.status, bifang.target_id, bifang.logs, bifang.favorites) == (STATUS_MAP, BIFANG_ID, 9, 8)
    assert bifang.favorite_users == ("legacy:bifangUser",)
    li = plan[LI.legacy_id]
    assert (li.status, li.target_id, li.logs, li.favorites, li.names) == (STATUS_MAP, LI_ID, 0, 8, ("李庆申",))
    assert plan["legacy:nobody"].status == STATUS_SKIP  # 没有姓名可对，可用 --map 手工指定


def test_unknown_favorite_owner_can_be_mapped_by_hand() -> None:
    plan = _by_id(plan_remap([], favorites=[FavoriteCount("legacy:nobody", 2)], overrides={"legacy:nobody": LI_ID}))
    assert plan["legacy:nobody"].status == STATUS_MAP
    assert plan["legacy:nobody"].favorite_users == ("legacy:nobody",)


def test_legacy_accounts_reads_snapshot_favorites_once_per_account() -> None:
    rows = [
        {"account": "bifangUser", "legacy_user_id": "1808757329305886722", "user_name": "毕方普通用户"},
        {"account": "bifangUser", "legacy_user_id": "1808757329305886722", "user_name": "毕方普通用户"},
        {"account": "", "legacy_user_id": "1", "user_name": "缺账号"},
    ]
    assert legacy_accounts(rows) == [BIFANG]


async def test_apply_moves_favorites_with_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    moved: list[tuple[str, str]] = []

    async def fake_counts(_session: object) -> list[ActorLogCount]:
        return [ActorLogCount(BIFANG.legacy_id, "毕方普通用户", 9)]

    async def fake_favorites(_session: object) -> list[FavoriteCount]:
        return [FavoriteCount("legacy:bifangUser", 8)]

    async def fake_reassign(_session: object, *, old_id: str, new_id: str) -> int:
        return 9

    async def fake_move(_session: object, *, old_user_id: str, new_user_id: str) -> int:
        moved.append((old_user_id, new_user_id))
        return 7  # 新账号已经收藏过的那一条删掉了，不算改写

    monkeypatch.setattr(repo, "actor_log_counts", fake_counts)
    monkeypatch.setattr(repo, "legacy_favorite_counts", fake_favorites)
    monkeypatch.setattr(repo, "reassign_actor", fake_reassign)
    monkeypatch.setattr(repo, "reassign_favorites", fake_move)

    _, changed = await svc.remap_legacy_actors(
        object(),  # type: ignore[arg-type]
        apply=True,
        accounts=[BIFANG],
        iam_users=[IamUser(BIFANG_ID, "毕方普通用户")],
    )
    assert moved == [("legacy:bifangUser", BIFANG_ID)]
    assert changed == svc.RemapCounts(logs=9, favorites=7)


def test_cli_parsers_and_report() -> None:
    users = load_iam_users(f"﻿id,display_name\n{ZHAO},赵佳莹\n".lstrip("﻿"))
    assert users == [IamUser(ZHAO, "赵佳莹")]
    with pytest.raises(SystemExit):
        load_iam_users("uid,name\n1,a\n")
    assert load_map('{"1": "x"}') == {"1": "x"}
    with pytest.raises(SystemExit):
        load_map("[]")

    text = format_plan(plan_remap([ActorLogCount("1", "赵佳莹", 3), ActorLogCount(ZHAO, "赵佳莹", 1)]))
    assert ZHAO in text
    assert "改写 1 个（3 条日志、0 条收藏）" in text
