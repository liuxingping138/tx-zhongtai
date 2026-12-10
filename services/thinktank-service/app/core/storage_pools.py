"""对象存储（MinIO）的进程级 httpx 连接池，lifespan 关闭时释放。"""

from __future__ import annotations

import httpx

# 池名 -> 保持的空闲连接数。下载、文本原文的流交给浏览器，
# 连接占多久看对方读多快：和上传、预览取源共用池时，一个人开三十来个慢下载就让全体 503，所以单独一个池。
_POOLS = {"shared": 16, "download": 8}
_clients: dict[str, httpx.AsyncClient] = {}


def _pooled(name: str) -> httpx.AsyncClient:
    client = _clients.get(name)
    if client is None or client.is_closed:
        limits = httpx.Limits(max_connections=32, max_keepalive_connections=_POOLS[name])
        client = _clients[name] = httpx.AsyncClient(limits=limits)
    return client


def storage_client() -> httpx.AsyncClient:
    return _pooled("shared")


def download_client() -> httpx.AsyncClient:
    return _pooled("download")


async def close_storage_client() -> None:
    for client in list(_clients.values()):
        if not client.is_closed:
            await client.aclose()
    _clients.clear()
