"""对象存储流式下载：客户端在开始下发前断开时，也要把 httpx 的流式响应关掉，不占着连接池。"""

from __future__ import annotations

import httpx

from app.core import storage
from app.knowledge.api import content_response
from app.knowledge.application import knowledge, knowledge_preview


def _response(body: bytes = b"abc") -> httpx.Response:
    return httpx.Response(200, stream=httpx.ByteStream(body))


async def test_an_unread_stream_is_still_closed() -> None:
    # 从没开始读的异步生成器，aclose 不会执行它的 finally；包装对象直接关响应。
    resp = _response()
    chunks = storage.MinioChunks(resp, 1024, "a.pdf")
    await storage.close_stream(chunks)
    assert resp.is_closed


async def test_a_fully_read_stream_closes_once_and_closing_again_is_harmless() -> None:
    resp = _response(b"hello")
    chunks = storage.MinioChunks(resp, 2, "a.pdf")
    assert b"".join([chunk async for chunk in chunks]) == b"hello"
    assert resp.is_closed
    await storage.close_stream(chunks)


async def test_local_streams_without_aclose_are_ignored() -> None:
    class Plain:
        def __aiter__(self) -> Plain:
            return self

        async def __anext__(self) -> bytes:
            raise StopAsyncIteration

    await storage.close_stream(Plain())


def test_file_responses_close_the_stream_in_the_background() -> None:
    resp = _response()
    result = knowledge_preview.FileStreamResult(
        stream=storage.MinioChunks(resp, 1024, "a.pdf"), filename="a.pdf", media_type="application/pdf"
    )
    response = content_response.streamed(result, {})
    assert response.background is not None
    assert response.background.func is knowledge.close_file_stream
    assert response.background.args == (result,)


async def test_client_facing_streams_use_their_own_pool(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """下载流的连接占多久由读者决定：和上传、预览取源共用一个池时，三十来个慢读者就让全体 503。"""

    from types import SimpleNamespace

    used: list[str] = []

    def client(name: str) -> httpx.AsyncClient:
        def handler(_request: httpx.Request) -> httpx.Response:
            used.append(name)
            return httpx.Response(200, content=b"x")

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(storage, "storage_client", lambda: client("shared"))
    monkeypatch.setattr(storage, "download_client", lambda: client("download"))
    settings = SimpleNamespace(
        storage_dir=str(tmp_path),
        minio_endpoint="http://127.0.0.1:9",
        minio_bucket="b",
        minio_access_key="k",
        minio_secret_key="s",
        minio_region="us-east-1",
        minio_timeout_seconds=1.0,
    )
    for client_facing in (True, False):
        opened = await storage.stream_object(settings, "k/a.txt", client_facing=client_facing)  # type: ignore[arg-type]
        assert opened is not None
        await storage.close_stream(opened[0])
    assert used == ["download", "shared"]
