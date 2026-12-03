"""有效权限的四个入口（authorize 单查、一组模块取最高、按人批量、按前缀查数据范围）都经同一个 grant_levels 拼查询。

原来是四条几乎一样的查询、只靠注释「口径一致」维持，改一处漏一处就是授权口径分裂；
这一层单测用的是替身，SQL 写错测不出来。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from app.repositories import resources as repo

USER, OTHER = uuid.uuid4(), uuid.uuid4()
ROWS = [
    (USER, "policy.sources", "READ"),
    (USER, "policy.sources", "EXPORT"),
    (USER, "policy.base_tags", "MANAGE"),
    (OTHER, "policy.sources", "MANAGE"),
]


class _Session:
    def __init__(self) -> None:
        self.statements: list[Any] = []

    async def execute(self, stmt: Any) -> Any:
        self.statements.append(stmt)
        return SimpleNamespace(all=lambda: ROWS)


def _sql(stmt: Any) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


def test_one_builder_covers_active_roles_and_direct_grants() -> None:
    sql = _sql(repo.grant_levels([USER], repo.Resource.id == uuid.uuid4()))
    assert "UNION ALL" in sql
    assert "iam_roles.status" in sql and "iam_user_grants" in sql and "iam_user_roles" in sql


ENTRIES = [
    ("effective_level", lambda s: repo.effective_level(s, USER, uuid.uuid4())),
    ("max_effective_level", lambda s: repo.max_effective_level(s, USER, [uuid.uuid4()])),
    ("list_effective_levels_for_users", lambda s: repo.list_effective_levels_for_users(s, [USER, OTHER])),
    ("list_effective_levels_by_prefixes", lambda s: repo.list_effective_levels_by_prefixes(s, USER, ["policy."])),
]


@pytest.mark.parametrize(("name", "call"), ENTRIES, ids=[name for name, _ in ENTRIES])
async def test_every_entry_goes_through_the_builder(monkeypatch: pytest.MonkeyPatch, name: str, call: Any) -> None:
    built: list[Any] = []
    real = repo.grant_levels

    def spy(user_ids: Any, resources: Any) -> Any:
        stmt = real(user_ids, resources)
        built.append(stmt)
        return stmt

    monkeypatch.setattr(repo, "grant_levels", spy)
    session = _Session()
    await call(session)
    assert built and session.statements == built, f"{name} 没经 grant_levels 拼查询"


async def test_levels_are_combined_per_user_and_module() -> None:
    by_user = await repo.list_effective_levels_for_users(_Session(), [USER, OTHER])  # type: ignore[arg-type]
    assert by_user == {
        USER: {"policy.sources": "EXPORT", "policy.base_tags": "MANAGE"},
        OTHER: {"policy.sources": "MANAGE"},
    }
    # 一组模块取最高：EXPORT 和 MANAGE 能力合起来是 FULL
    assert await repo.max_effective_level(_Session(), USER, [uuid.uuid4()]) == "FULL"  # type: ignore[arg-type]
    assert await repo.max_effective_level(_Session(), USER, []) is None  # type: ignore[arg-type]
    assert await repo.list_effective_levels_by_prefixes(_Session(), USER, [" "]) == {}  # type: ignore[arg-type]
