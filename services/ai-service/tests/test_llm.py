from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.core import llm
from app.core.llm import LlmRequest, _StreamState, extract_usage, parse_sse_line, stream_responses


def _sse(*events: dict[str, Any]) -> bytes:
    return "".join(f"data: {json.dumps(event, ensure_ascii=False)}\n\n" for event in events).encode()


async def _collect(handler: Any) -> list[dict[str, Any]]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        request = LlmRequest("https://llm.example/v1/", "k", {"model": "m"}, 5.0)
        return [event async for event in stream_responses(request, client)]


async def test_stream_normalizes_text_reasoning_search_usage_and_response_id() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        body = (
            _sse(
                {"type": "response.created", "response": {"id": "tmp"}},
                {"type": "response.reasoning_text.delta", "delta": "想一想"},
                {"type": "response.web_search_call.in_progress"},
                {"type": "response.output_text.delta", "delta": "你好"},
                {"type": "response.output_text.delta", "content": [{"text": "！"}]},
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp_1",
                        "status": "completed",
                        "usage": {"input_tokens": 10, "output_tokens": 5, "tool_usage": {"web_search": 2}},
                    },
                },
            )
            + b"data: [DONE]\n\n"
        )
        return httpx.Response(200, content=body)

    events = await _collect(handler)
    assert seen == {"url": "https://llm.example/v1/responses", "auth": "Bearer k"}
    assert events == [
        {"reasoning": "想一想"},
        {"tool_event": {"stage": "web_search_in_progress", "message": "已发起联网搜索"}},
        {"text": "你好"},
        {"text": "！"},
        {"usage": {"input_tokens": 10, "output_tokens": 5, "cached_tokens": 0, "total_tokens": 15, "web_search": 2}},
        {"response_id": "resp_1"},
    ]


async def test_http_error_becomes_readable_message_without_raising() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    assert await _collect(handler) == [{"error": "模型接口返回 HTTP 429：rate limited", "retryable": True}]


async def test_client_errors_are_not_retried() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "bad model"}})

    assert await _collect(handler) == [{"error": "模型接口返回 HTTP 400：bad model", "retryable": False}]


async def test_network_failures_are_reported() -> None:
    def timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def refused(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nope")

    # 还没拿到 2xx 就超时：请求没被接收，不按字数估费（accepted=False）。
    assert await _collect(timeout) == [{"error": "模型接口响应超时，请稍后重试", "retryable": True, "accepted": False}]
    assert (await _collect(refused))[0]["error"].startswith("无法连接模型接口（ConnectError）")


@pytest.mark.parametrize(
    ("events", "tail"),
    [
        ([{"type": "response.output_text.delta", "delta": "半句"}], "回答被提前截断，未收到完成事件，请稍后重试"),
        ([], "模型未返回任何内容，请稍后重试"),
    ],
)
async def test_stream_without_completion_reports_truncation(events: list[dict[str, Any]], tail: str) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_sse(*events))

    assert (await _collect(handler))[-1] == {"error": tail, "retryable": True, "accepted": True}


def test_failed_events_and_incomplete_status_report_errors_without_response_id() -> None:
    state = _StreamState()
    failed = state.handle({"type": "response.failed", "error": {"message": "坏了"}})
    assert failed == [{"error": "模型未正常完成：坏了", "accepted": True}]
    incomplete = state.handle(
        {
            "type": "response.completed",
            "response": {"id": "r", "status": "incomplete", "incomplete_details": {"reason": "max_tokens"}},
        }
    )
    assert incomplete == [{"error": "模型未正常完成：max_tokens", "accepted": True}]
    assert state.finish() == []
    assert state.handle({"type": "response.output_text.delta", "delta": ""}) == []
    assert state.handle({"type": "response.web_search_call.weird"})[0]["tool_event"]["message"] == "联网搜索：weird"


@pytest.mark.parametrize(
    ("event", "retryable"),
    [
        ({"type": "error", "error": {"code": "rate_limit_exceeded", "message": "too fast"}}, True),
        ({"type": "response.failed", "response": {"error": {"type": "server_error", "message": "503"}}}, True),
        ({"type": "response.error", "error": {"code": "overloaded", "message": "busy"}}, True),
        ({"type": "error", "error": {"code": "502", "message": "bad gateway"}}, True),
        (
            {
                "type": "response.completed",
                "response": {"id": "r", "status": "failed", "error": {"code": "429", "message": "rate limit"}},
            },
            True,
        ),
        (
            {
                "type": "response.incomplete",
                "response": {"incomplete_details": {"reason": "max_output_tokens"}},
            },
            False,
        ),
        ({"type": "response.failed", "response": {"error": {"code": "content_filter", "message": "blocked"}}}, False),
        ({"type": "error", "error": {"code": "invalid_api_key", "message": "bad key"}}, False),
    ],
)
def test_sse_error_events_classify_transient_vs_deterministic_retryability(
    event: dict[str, Any], retryable: bool
) -> None:
    items = _StreamState().handle(event)
    assert len(items) == 1 and "error" in items[0]
    assert bool(items[0].get("retryable")) is retryable


def test_usage_and_sse_parsing_edge_cases() -> None:
    assert extract_usage({"usage": {"prompt_tokens": 3, "completion_tokens": 4}}) == {
        "input_tokens": 3,
        "output_tokens": 4,
        "cached_tokens": 0,
        "total_tokens": 7,
    }
    assert extract_usage({"usage": {}}) is None
    assert extract_usage(None) is None
    assert parse_sse_line("event: x") is None
    assert parse_sse_line("data: not json") is None
    assert parse_sse_line("data: [1]") is None
    assert parse_sse_line('data: {"type": "a"}') == {"type": "a"}


async def test_a_line_without_end_is_not_buffered_forever(monkeypatch: pytest.MonkeyPatch) -> None:
    """不换行的超长响应不能一直攒在内存里：超过单行上限就放弃，并标明请求已被接收（要按字数估费）。"""

    monkeypatch.setattr(llm, "_LINE_LIMIT", 100)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"data: " + b"x" * 1000)

    assert await _collect(handler) == [{"error": "模型接口返回的单条数据过大，已放弃这次回答", "accepted": True}]


async def test_a_huge_error_page_is_only_read_in_part(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "_ERROR_READ_LIMIT", 10)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(502, content=b"<html>" + b"x" * 100_000)

    events = await _collect(handler)
    assert events == [{"error": "模型接口返回 HTTP 502：<html>xxxx", "retryable": True}]


def test_extract_usage_handles_non_numeric_fields_with_warning(caplog: pytest.LogCaptureFixture) -> None:
    """usage 字段含非数字值时降级为 0 并记告警，不抛 ValueError/TypeError 拖垮整批。"""

    with caplog.at_level("WARNING", logger="ai.llm"):
        parsed = extract_usage(
            {"usage": {"input_tokens": "not-a-number", "output_tokens": {"bad": 1}, "total_tokens": "oops"}}
        )
    assert parsed == {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "total_tokens": 0}
    assert "llm_usage_invalid_int" in caplog.text
