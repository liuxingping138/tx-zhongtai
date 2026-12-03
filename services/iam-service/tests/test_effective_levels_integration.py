"""有效权限查询连真实 PostgreSQL 跑：启用角色 + 单独授权按模块取最高档，停用角色、未发布模块不算。

单测里 grant_levels 拼出的 SQL 没真正执行过，连接条件、过滤条件写错只有连库才看得出。
scripts/iam-integration.sh 建临时库 iam_test、迁移后带 IAM_INTEGRATION=1 跑。
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import delete

from app.core.database import SessionLocal, engine
from app.domain.enums import NodeType, RoleStatus
from app.domain.models import Resource, Role, RoleGrant, User, UserGrant, UserRole
from app.repositories import resources as repo

pytestmark = pytest.mark.skipif(os.environ.get("IAM_INTEGRATION") != "1", reason="需要独立 iam_test 数据库")
NOW = datetime(2026, 12, 1, tzinfo=UTC)
PREFIX = "itest."


@pytest_asyncio.fixture
async def world():
    assert engine.url.database == "iam_test", "拒绝在业务数据库执行破坏性测试"
    ids = {name: uuid.uuid4() for name in ("me", "other", "on", "off", "a", "b", "hidden", "dir")}
    async with SessionLocal() as session:
        session.add_all(
            [
                *(
                    User(
                        id=ids[name],
                        username=f"{PREFIX}{name}",
                        display_name=name,
                        password_hash="x",
                        last_login_ip="",
                        created_at=NOW,
                        updated_at=NOW,
                    )
                    for name in ("me", "other")
                ),
                Role(
                    id=ids["on"],
                    code=f"{PREFIX}on",
                    name="启用",
                    description="",
                    status=RoleStatus.ACTIVE,
                    created_at=NOW,
                    updated_at=NOW,
                ),
                Role(
                    id=ids["off"],
                    code=f"{PREFIX}off",
                    name="停用",
                    description="",
                    status=RoleStatus.DISABLED,
                    created_at=NOW,
                    updated_at=NOW,
                ),
                *(
                    Resource(
                        id=ids[name],
                        code=f"{PREFIX}{name}",
                        name=name,
                        service_code="itest",
                        node_type=NodeType.DIRECTORY if name == "dir" else NodeType.RESOURCE,
                        published=name != "hidden",
                    )
                    for name in ("a", "b", "hidden", "dir")
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                UserRole(user_id=ids["me"], role_id=ids["on"], created_at=NOW),
                UserRole(user_id=ids["me"], role_id=ids["off"], created_at=NOW),
                UserRole(user_id=ids["other"], role_id=ids["on"], created_at=NOW),
                RoleGrant(role_id=ids["on"], resource_id=ids["a"], level="READ", updated_at=NOW),
                RoleGrant(role_id=ids["on"], resource_id=ids["b"], level="EXPORT", updated_at=NOW),
                RoleGrant(role_id=ids["on"], resource_id=ids["hidden"], level="FULL", updated_at=NOW),
                RoleGrant(role_id=ids["on"], resource_id=ids["dir"], level="FULL", updated_at=NOW),
                RoleGrant(role_id=ids["off"], resource_id=ids["a"], level="FULL", updated_at=NOW),  # 停用角色不算
                UserGrant(user_id=ids["me"], resource_id=ids["a"], level="MANAGE", updated_at=NOW),
                UserGrant(user_id=ids["me"], resource_id=ids["b"], level="MANAGE", updated_at=NOW),
            ]
        )
        await session.commit()
    yield ids
    async with SessionLocal() as session:
        await session.execute(delete(UserGrant).where(UserGrant.user_id.in_([ids["me"], ids["other"]])))
        await session.execute(delete(UserRole).where(UserRole.user_id.in_([ids["me"], ids["other"]])))
        await session.execute(delete(RoleGrant).where(RoleGrant.role_id.in_([ids["on"], ids["off"]])))
        await session.execute(delete(Role).where(Role.id.in_([ids["on"], ids["off"]])))
        await session.execute(delete(User).where(User.id.in_([ids["me"], ids["other"]])))
        await session.execute(delete(Resource).where(Resource.code.startswith(PREFIX)))
        await session.commit()
    await engine.dispose()


async def test_one_module_combines_active_roles_and_direct_grants(world: dict[str, uuid.UUID]) -> None:
    async with SessionLocal() as session:
        # 角色给查看、单独给管理：合起来查看+管理；停用角色给的 FULL 不算
        assert await repo.effective_level(session, world["me"], world["a"]) == "MANAGE"
        # 导出 + 管理 = FULL
        assert await repo.effective_level(session, world["me"], world["b"]) == "FULL"
        assert await repo.effective_level(session, world["other"], world["a"]) == "READ"
        assert await repo.max_effective_level(session, world["other"], [world["a"], world["b"]]) == "EXPORT"
        assert await repo.max_effective_level(session, world["me"], [world["a"], world["b"]]) == "FULL"


async def test_lists_only_count_published_leaf_modules(world: dict[str, uuid.UUID]) -> None:
    expected_me = {f"{PREFIX}a": "MANAGE", f"{PREFIX}b": "FULL"}
    async with SessionLocal() as session:
        assert await repo.list_effective_levels(session, world["me"]) == expected_me
        by_user = await repo.list_effective_levels_for_users(session, [world["me"], world["other"]])
        assert by_user == {world["me"]: expected_me, world["other"]: {f"{PREFIX}a": "READ", f"{PREFIX}b": "EXPORT"}}
        assert await repo.list_effective_levels_by_prefixes(session, world["me"], [f"{PREFIX}b"]) == {
            f"{PREFIX}b": "FULL"
        }
