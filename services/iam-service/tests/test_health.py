from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import main as iam_main
from app.main import app


def test_health_live() -> None:
    client = TestClient(app)
    resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "live"}


def test_unknown_route_returns_unified_404() -> None:
    client = TestClient(app)
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "RESOURCE_NOT_FOUND"
    assert body["data"] is None


@pytest.mark.asyncio
async def test_lifespan_disposes_both_engines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(iam_main, "ensure_jwt_keys", lambda *_args, **_kwargs: None)
    close_redis = AsyncMock()
    dispose_main = AsyncMock()
    dispose_side = AsyncMock()
    monkeypatch.setattr(iam_main, "close_redis", close_redis)
    monkeypatch.setattr(iam_main, "engine", SimpleNamespace(dispose=dispose_main))
    monkeypatch.setattr(iam_main, "side_engine", SimpleNamespace(dispose=dispose_side))

    async with iam_main.lifespan(app):
        pass

    close_redis.assert_awaited_once()
    dispose_side.assert_awaited_once()
    dispose_main.assert_awaited_once()
