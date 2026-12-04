from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.application.event_map import map_outbox_to_ingest
from app.application.outbox_policy import next_retry_delay, next_status, should_park
from app.application.redact import redact
from app.domain.enums import OutboxStatus
from app.domain.models import OutboxEvent


def test_backoff_and_park() -> None:
    assert next_retry_delay(attempts=1, base_seconds=2, cap_seconds=300).total_seconds() == 2
    assert next_retry_delay(attempts=4, base_seconds=2, cap_seconds=300).total_seconds() == 16
    assert next_retry_delay(attempts=20, base_seconds=2, cap_seconds=10).total_seconds() == 10
    assert should_park(attempts=8, max_attempts=8) is True
    assert next_status(attempts=3, max_attempts=8) == OutboxStatus.FAILED
    assert next_status(attempts=8, max_attempts=8) == OutboxStatus.DEAD


def test_map_login_and_redact_password() -> None:
    event = OutboxEvent(
        event_id=uuid.uuid4(),
        event_type="auth.login.succeeded",
        schema_version=1,
        payload={
            "actor_id": "u1",
            "actor_name": "管理员",
            "username": "admin",
            "password": "should-not-leak",
            "outcome": "success",
            "request_id": "r1",
        },
        status=OutboxStatus.PENDING,
        attempts=0,
        created_at=datetime.now(UTC),
    )
    body = map_outbox_to_ingest(event)
    assert body["module_code"] == "auth"
    assert body["action_code"] == "login"
    assert body["actor_name_snapshot"] == "管理员"
    assert "source_service" not in body
    assert body["changes"]["password"] == "***REDACTED***"
    assert redact({"temporary_password": "x"})["temporary_password"] == "***REDACTED***"


def test_failed_login_with_an_unknown_username_has_no_actor() -> None:
    """对不上账号的失败（乱填的用户名）不当操作人：操作人筛选项会被垃圾值塞满。输入的用户名还在目标里。"""

    def event(payload: dict[str, str]) -> OutboxEvent:
        return OutboxEvent(
            event_id=uuid.uuid4(),
            event_type="auth.login.failed",
            schema_version=1,
            payload={"username": "x-7f3a", "outcome": "failure", "reason": "unauthenticated", **payload},
            status=OutboxStatus.PENDING,
            attempts=0,
            created_at=datetime.now(UTC),
        )

    unknown = map_outbox_to_ingest(event({}))
    assert (unknown["actor_name_snapshot"], unknown["target_id"]) == (None, "x-7f3a")
    known = map_outbox_to_ingest(event({"actor_id": "u1", "actor_name": "张三"}))
    assert known["actor_name_snapshot"] == "张三"


def test_map_unknown_event_type_keeps_type() -> None:
    event = OutboxEvent(
        event_id=uuid.uuid4(),
        event_type="custom.future.event",
        schema_version=1,
        payload={"outcome": "success"},
        status=OutboxStatus.PENDING,
        attempts=0,
        created_at=datetime.now(UTC),
    )
    body = map_outbox_to_ingest(event)
    assert body["module_code"] == "iam"
    assert body["action_code"] == "custom.future.event"


def test_user_export_is_filed_under_user_management() -> None:
    # 没登记的话入库成模块 iam、动作是原始事件名，按「用户管理」筛操作日志看不到导出。
    event = OutboxEvent(
        event_id=uuid.uuid4(),
        event_type="iam.user.exported",
        schema_version=1,
        payload={"actor_id": "u1", "actor_name": "管理员", "outcome": "success", "count": 3},
        status=OutboxStatus.PENDING,
        attempts=0,
        created_at=datetime.now(UTC),
    )
    body = map_outbox_to_ingest(event)
    assert (body["module_code"], body["action_code"], body["target_type"]) == ("system.users", "export", "user")


def test_role_protect_denied_is_filed_under_system_roles() -> None:
    event = _admin_event(
        "iam.role.protect_denied",
        {"actor_id": "u1", "actor_name": "角色管理员", "role_id": "r1", "outcome": "denied"},
    )
    body = map_outbox_to_ingest(event)
    assert (body["module_code"], body["action_code"], body["target_type"]) == ("system.roles", "protect", "role")
    assert body["target_id"] == "r1"
    assert body["outcome"] == "denied"


def _admin_event(event_type: str, payload: dict[str, str]) -> OutboxEvent:
    return OutboxEvent(
        event_id=uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        payload=payload,
        status=OutboxStatus.PENDING,
        attempts=0,
        created_at=datetime.now(UTC),
    )


def test_admin_event_username_is_the_target_not_the_actor() -> None:
    """建人、删人、分配角色的 username 是被操作的人：不能记成操作日志的「人员」。"""

    created = map_outbox_to_ingest(
        _admin_event("iam.user.created", {"actor_id": "a1", "target_id": "u9", "username": "newbie"})
    )
    assert created["actor_name_snapshot"] is None
    named = map_outbox_to_ingest(
        _admin_event(
            "iam.user.created", {"actor_id": "a1", "actor_name": "管理员", "target_id": "u9", "username": "newbie"}
        )
    )
    assert named["actor_name_snapshot"] == "管理员"
    # 登录事件里的 username 就是本人，照旧认
    login = map_outbox_to_ingest(_admin_event("auth.logout", {"actor_id": "u1", "username": "zhang"}))
    assert login["actor_name_snapshot"] == "zhang"


async def test_enqueue_fills_actor_name_from_actor_id() -> None:
    from app.domain.models import User
    from app.repositories import outbox as outbox_repo

    admin_id = uuid.uuid4()

    class _Session:
        def __init__(self) -> None:
            self.added: list[OutboxEvent] = []
            self.gets = 0

        async def get(self, model: object, ident: uuid.UUID) -> User | None:
            self.gets += 1
            assert model is User
            return User(id=admin_id, username="admin", display_name="管理员") if ident == admin_id else None

        def add(self, obj: OutboxEvent) -> None:
            self.added.append(obj)

    session = _Session()
    payload = {"actor_id": str(admin_id), "target_id": "d1", "name": "研究部"}
    event = await outbox_repo.enqueue(session, event_type="iam.department.created", payload=payload)  # type: ignore[arg-type]
    assert event.payload["actor_name"] == "管理员"
    assert "actor_name" not in payload  # 不改调用方的字典
    # 已带名字、没有操作人、id 不是 UUID 的都不查
    for given in ({"actor_id": str(admin_id), "actor_name": "张三"}, {"username": "x"}, {"actor_id": "system"}):
        await outbox_repo.enqueue(session, event_type="iam.x", payload=given)  # type: ignore[arg-type]
    assert session.gets == 1
    assert session.added[1].payload["actor_name"] == "张三"
