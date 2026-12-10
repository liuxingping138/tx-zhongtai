"""写入审计时按来源服务核对模块：拿到别的服务写入密钥的人不能伪造登录、权限类审计。"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from platform_common.errors import ApiError

from app.application.ingest import ingest_event
from app.application.schemas import IngestRequest
from app.domain.sources import SERVICE_MODULE_ROOTS, module_allowed

REPO = Path(__file__).resolve().parents[3]
# 各服务登记审计事件元数据的文件：(模块, 动作, 目标类型, 说明) 四元组的第一项是模块编码。
EMITTERS = {
    "policy-service": "services/policy-service/app/common/audit_emit.py",
    "codebook-service": "services/codebook-service/app/application/audit_emit.py",
    "ai-service": "services/ai-service/app/application/audit_emit.py",
    "thinktank-service": "services/thinktank-service/app/common/audit_emit.py",
    "tender-service": "services/tender-service/app/application/audit_emit.py",
}
META = re.compile(r':\s*\(\s*"([a-z_]+(?:\.[a-z_]+)*)",\s*"')


def _body(module_code: str) -> IngestRequest:
    return IngestRequest(
        event_id=uuid.uuid4(),
        occurred_at=datetime.now(UTC),
        outcome="success",
        module_code=module_code,
        action_code="login",
        actor_id="u1",
        actor_name_snapshot="张三",
    )


async def test_other_services_cannot_write_iam_modules() -> None:
    session = MagicMock()
    session.commit = AsyncMock()
    for module in ("auth", "system.users", "system.permissions", "thinktank.knowledge"):
        with pytest.raises(ApiError, match="不能写模块"):
            await ingest_event(session, source_service="policy-service", body=_body(module), max_bytes=65536)
    session.add.assert_not_called()


def test_iam_and_own_modules_are_allowed() -> None:
    assert module_allowed("iam-service", "auth")
    assert module_allowed("iam-service", "policy.sources")
    assert module_allowed("tender-service", "tender.list")
    assert module_allowed("tender-service", "system.scheduler")
    assert not module_allowed("tender-service", "system.users")
    assert not module_allowed("unknown-service", "tender.list")


@pytest.mark.parametrize("service", sorted(EMITTERS))
def test_every_registered_event_module_is_allowed_for_its_service(service: str) -> None:
    """新加的审计事件写了别的模块却没登记，审计服务回 400，发件方直接置 dead：这些记录就丢了。"""

    assert service in SERVICE_MODULE_ROOTS
    text = (REPO / EMITTERS[service]).read_text(encoding="utf-8")
    modules = set(META.findall(text))
    assert modules, f"{EMITTERS[service]} 里没认出事件元数据，检查正则"
    assert not {module for module in modules if not module_allowed(service, module)}
