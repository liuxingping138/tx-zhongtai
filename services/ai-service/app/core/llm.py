"""大模型 Responses 接口的流式客户端。字节方舟和百度千帆的 /responses 事件格式一致，共用这一份。

只做两件事：发请求、把服务端事件归一成下面几种字典，逐个产出：
    {"text": 增量}          {"reasoning": 思考过程增量}
    {"tool_event": {...}}   联网搜索进度
    {"usage": {...}}        token 用量（含命中上下文缓存的 cached_tokens），联网次数在 usage["web_search"]
    {"error": 中文说明}     {"response_id": id}  只在正常完成时给，供多轮对话接续
错误事件可能带 "retryable": True：限流、5xx、超时、断连、被截断，换个时间重发大概率能成功。
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("ai.llm")
_CONNECT_TIMEOUT = 10.0
_ERROR_BODY_LIMIT = 300
# 非 2xx 时最多读这么多字节的响应体找错误说明：网关偶尔回一整页 HTML 甚至更大，整份读进内存没有意义。
_ERROR_READ_LIMIT = 64 * 1024
# 一条事件（一行）最长这么多字符。完成事件带着整段回答，正常远小于它；没有换行的异常响应不能一直攒在内存里。
_LINE_LIMIT = 16 * 1024 * 1024
_RATE_LIMITED = 429
_SERVER_ERROR = 500
_COMPLETED = ("response.completed", "response.done")
_FAILED = ("response.failed", "response.incomplete", "response.error", "error")
_OK_STATUSES = ("completed", "succeeded", "success")
_RETRYABLE_ERROR_MARKERS = (
    "rate_limit",
    "rate limit",
    "too_many_requests",
    "server_error",
    "internal_error",
    "overloaded",
    "service_unavailable",
    "bad_gateway",
    "gateway_timeout",
    "timeout",
    "temporarily_unavailable",
    "429",
    "502",
    "503",
    "504",
)
_NON_RETRYABLE_ERROR_MARKERS = (
    "max_output_tokens",
    "max_tokens",
    "content_filter",
    "invalid_request",
    "authentication",
    "unauthorized",
    "permission",
    "invalid_api_key",
)
_SEARCH_TIPS = {
    "in_progress": "已发起联网搜索",
    "searching": "正在检索网络信息",
    "completed": "联网搜索完成，整理结果中",
}


@dataclass(frozen=True)
class LlmRequest:
    base_url: str
    api_key: str
    body: dict[str, Any]
    read_timeout: float
    # 一次提问从发出到答完最多多久（秒），由调用方套在整条流外面（见 row_asking.call_model_once）。
    # 读超时是两段数据之间的间隔：服务端一直发心跳行时，只靠它一行可以永远答不完、任务停不下来。
    total_timeout: float | None = None


class _LineTooLongError(Exception):
    pass


async def _lines(response: httpx.Response) -> AsyncIterator[str]:
    """按行切响应流，一行超过 _LINE_LIMIT 就放弃（httpx 的 aiter_lines 不限长度）。"""

    buffer = ""
    async for chunk in response.aiter_text():
        buffer += chunk
        while (index := buffer.find("\n")) >= 0:
            line, buffer = buffer[:index], buffer[index + 1 :]
            yield line.rstrip("\r")
        if len(buffer) > _LINE_LIMIT:
            raise _LineTooLongError
    if buffer:
        yield buffer.rstrip("\r")


def _pick(source: Any, *keys: str) -> Any:
    for key in keys:
        value = source.get(key) if isinstance(source, dict) else None
        if value is not None:
            return value
    return None


def _cached_tokens(usage: dict[str, Any], input_tokens: int) -> int:
    """输入里命中上下文缓存的 token。各家写法不同，按 Responses、Chat Completions、平铺的顺序找，都没有算 0。
    夹在 0 到输入 token 之间：缓存部分按缓存价、其余按输入价算钱，超出输入数会算出负的未命中部分。"""

    for parent in ("input_tokens_details", "prompt_tokens_details"):
        value = _pick(_pick(usage, parent), "cached_tokens")
        if value is not None:
            break
    else:
        value = _pick(usage, "cached_tokens")
    try:
        cached = int(value or 0)
    except (TypeError, ValueError):
        cached = 0
    return min(max(cached, 0), input_tokens)


def _safe_int(value: Any, field: str) -> int:
    if value is None or value == "":
        return 0
    try:
        return int(value)
    except (ValueError, TypeError):
        logger.warning("llm_usage_invalid_int field=%s value=%r", field, value)
        return 0


def extract_usage(response: Any) -> dict[str, int] | None:
    """统一成 input/output/total/cached_tokens；方舟在 usage.tool_usage.web_search 给权威的联网次数。"""

    usage = _pick(response, "usage")
    if not isinstance(usage, dict):
        return None
    input_tokens = _pick(usage, "input_tokens", "prompt_tokens")
    output_tokens = _pick(usage, "output_tokens", "completion_tokens")
    if input_tokens is None and output_tokens is None:
        return None
    in_tokens = _safe_int(input_tokens, "input_tokens")
    out_tokens = _safe_int(output_tokens, "output_tokens")
    result = {"input_tokens": in_tokens, "output_tokens": out_tokens}
    result["cached_tokens"] = _cached_tokens(usage, in_tokens)
    total_raw = _pick(usage, "total_tokens")
    result["total_tokens"] = (_safe_int(total_raw, "total_tokens") if total_raw is not None else 0) or (
        in_tokens + out_tokens
    )
    searches = _pick(_pick(usage, "tool_usage"), "web_search")
    if isinstance(searches, int | str) and str(searches).isdigit():
        result["web_search"] = int(searches)
    return result


def error_message(event: Any) -> str:
    for path in (
        ("error", "message"),
        ("error", "msg"),
        ("response", "error", "message"),
        ("response", "incomplete_details", "reason"),
        ("message",),
    ):
        current = event
        for key in path:
            current = current.get(key) if isinstance(current, dict) else None
        if current:
            return str(current)[:_ERROR_BODY_LIMIT]
    return "服务端未提供详细错误信息"


def _delta_text(event: dict[str, Any]) -> str:
    text = event.get("delta") or event.get("reasoning") or ""
    content = event.get("content")
    if not text and isinstance(content, list) and content and isinstance(content[0], dict):
        text = content[0].get("text") or ""
    return text if isinstance(text, str) else ""


def _is_retryable_event(event: dict[str, Any]) -> bool:
    values: list[Any] = [event.get("code"), event.get("status")]
    for container in (event.get("error"), _pick(event.get("response"), "error")):
        if isinstance(container, dict):
            values.extend(
                (container.get("code"), container.get("type"), container.get("status"), container.get("message"))
            )
    incomplete = _pick(event.get("response"), "incomplete_details")
    if isinstance(incomplete, dict):
        values.append(incomplete.get("reason"))
    joined = " ".join(str(val).lower() for val in values if val is not None and str(val).strip())
    if any(marker in joined for marker in _NON_RETRYABLE_ERROR_MARKERS):
        return False
    return any(marker in joined for marker in _RETRYABLE_ERROR_MARKERS)


def _error_event(event: dict[str, Any]) -> dict[str, Any]:
    # 流里的失败事件都在 2xx 之后：请求已被接收。
    out: dict[str, Any] = {"error": f"模型未正常完成：{error_message(event)}", "accepted": True}
    if _is_retryable_event(event):
        out["retryable"] = True
    return out


class _StreamState:
    def __init__(self) -> None:
        self.completed = False
        self.emitted_text = False

    def handle(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        kind = str(event.get("type") or "")
        if kind == "response.output_text.delta":
            text = _delta_text(event)
            self.emitted_text = self.emitted_text or bool(text)
            return [{"text": text}] if text else []
        if kind.startswith(("response.reasoning", "response.thinking")) and kind.endswith(".delta"):
            text = _delta_text(event)
            return [{"reasoning": text}] if text else []
        if kind.startswith("response.web_search_call."):
            stage = kind.rsplit(".", 1)[-1]
            message = _SEARCH_TIPS.get(stage, f"联网搜索：{stage}")
            return [{"tool_event": {"stage": f"web_search_{stage}", "message": message}}]
        if kind in _FAILED:
            self.completed = True
            # 写到输出上限被截停、内容被过滤时厂商照样按 token 收钱，用量要记上，不然账单少算。
            usage = extract_usage(event.get("response"))
            return [_error_event(event), *([{"usage": usage}] if usage else [])]
        if kind in _COMPLETED:
            self.completed = True
            return self._completed(event)
        return []

    @staticmethod
    def _completed(event: dict[str, Any]) -> list[dict[str, Any]]:
        raw = event.get("response")
        response: dict[str, Any] = raw if isinstance(raw, dict) else {}
        out: list[dict[str, Any]] = []
        status = response.get("status")
        failed = bool(status) and status not in _OK_STATUSES
        if failed:
            out.append(_error_event(event))
        usage = extract_usage(response)
        if usage:
            out.append({"usage": usage})
        # 只采纳完成事件里的 id：response.created 里的是临时的，没走到完成服务端不保存，下一轮带上去会报找不到。
        if response.get("id") and not failed:
            out.append({"response_id": response["id"]})
        return out

    def finish(self) -> list[dict[str, Any]]:
        # accepted：请求已被接收（2xx），厂商多半已按读进去的提示词收费，调用方没拿到用量时要按字数估。
        if self.completed:
            return []
        if self.emitted_text:
            return [{"error": "回答被提前截断，未收到完成事件，请稍后重试", "retryable": True, "accepted": True}]
        return [{"error": "模型未返回任何内容，请稍后重试", "retryable": True, "accepted": True}]


def parse_sse_line(line: str) -> dict[str, Any] | None:
    if not line.startswith("data:"):
        return None
    payload = line[5:].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        event = json.loads(payload)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


async def _http_error(response: httpx.Response) -> str:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        chunks.append(chunk)
        size += len(chunk)
        if size >= _ERROR_READ_LIMIT:
            break
    body = b"".join(chunks)[:_ERROR_READ_LIMIT].decode("utf-8", "replace")
    try:
        detail = error_message(json.loads(body))
    except json.JSONDecodeError:
        detail = body[:_ERROR_BODY_LIMIT] or "无响应内容"
    return f"模型接口返回 HTTP {response.status_code}：{detail}"


async def stream_responses(
    request: LlmRequest, client: httpx.AsyncClient | None = None
) -> AsyncGenerator[dict[str, Any]]:
    """发起一次流式调用。网络异常、非 2xx 都转成 {"error": ...} 产出，不抛给调用方，批量里一条失败不拖垮整批。"""

    timeout = httpx.Timeout(request.read_timeout, connect=_CONNECT_TIMEOUT)
    owned = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    state = _StreamState()
    headers = {
        "Authorization": f"Bearer {request.api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    url = request.base_url.rstrip("/") + "/responses"
    accepted = False
    try:
        async with http.stream("POST", url, json=request.body, headers=headers, timeout=timeout) as response:
            if response.status_code // 100 != 2:  # noqa: PLR2004  2xx 判断
                retryable = response.status_code == _RATE_LIMITED or response.status_code >= _SERVER_ERROR
                yield {"error": await _http_error(response), "retryable": retryable}
                return
            accepted = True
            async for line in _lines(response):
                event = parse_sse_line(line)
                if event is None:
                    continue
                for item in state.handle(event):
                    yield item
        for item in state.finish():
            yield item
    except _LineTooLongError:
        yield {"error": "模型接口返回的单条数据过大，已放弃这次回答", "accepted": True}
    except httpx.TimeoutException:
        yield {"error": "模型接口响应超时，请稍后重试", "retryable": True, "accepted": accepted}
    except httpx.HTTPError as exc:
        message = f"无法连接模型接口（{type(exc).__name__}），请稍后重试"
        yield {"error": message, "retryable": True, "accepted": accepted}
    finally:
        if owned:
            await http.aclose()
