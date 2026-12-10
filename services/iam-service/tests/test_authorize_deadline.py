"""authorize 的服务端时限：调用方 2 秒就放弃，这边不能还在主池里排几十秒。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest
from platform_common.errors import DependencyUnavailableError

from app.api import internal
from app.api.schemas import AuthorizeRequest
from app.core.config import get_settings


async def test_authorize_gives_up_at_its_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings().model_copy(update={"authorize_deadline_seconds": 0.05})
    calls: list[str] = []

    async def slow_principal(*_args: Any, **_kwargs: Any) -> Any:
        calls.append("principal")
        await asyncio.sleep(5)  # 主池排队

    monkeypatch.setattr(internal, "require_internal_caller", lambda *_a: "policy-service")
    monkeypatch.setattr(internal, "principal_from_access_token", slow_principal)
    body = AuthorizeRequest(access_token="t", resource="policy.sources", action="read")
    started = time.monotonic()
    with pytest.raises(DependencyUnavailableError):
        await internal.authorize(body, request=object(), session=object(), settings=settings)  # type: ignore[arg-type]
    assert calls == ["principal"]
    assert time.monotonic() - started < 1
