from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import DEFAULT_MAX_BYTES, app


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


def test_request_body_limit_rejects_oversized_payload() -> None:
    client = TestClient(app)
    resp = client.post(
        "/api/v1/audit/visits",
        content=b"x" * (DEFAULT_MAX_BYTES + 1),
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 413
    body = resp.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert resp.headers.get("x-request-id")
