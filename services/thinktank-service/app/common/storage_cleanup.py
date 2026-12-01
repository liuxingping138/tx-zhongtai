"""上传写库失败后的对象存储补偿清理。

只在确认库里没有这一行时才删对象：COMMIT 已在库里生效、只是回包时连接断了的话，删了就成了一行指向空文件的记录
（之后下载只能拿到摘要 txt），宁可留一个孤儿对象（记日志）也不丢文件。
请求被取消（客户端断开）时清理也要做完：放进独立任务并 shield，取消只打断等待、不打断清理。
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from platform_common.logging_setup import get_logger

from app.core import storage
from app.core.database import SessionLocal

logger = get_logger(__name__)

CommitCheck = Callable[[], Awaitable[bool | None]]
_PENDING: set[asyncio.Task[None]] = set()


async def row_committed(model: Any, file_id: uuid.UUID) -> bool | None:
    """另开会话看这一行有没有落库；查不了（库连不上）返回 None。"""

    try:
        async with SessionLocal() as session:
            return await session.get(model, file_id) is not None
    except Exception as exc:  # noqa: BLE001  查不了就按「不确定」处理，保留对象
        logger.warning("upload_commit_check_failed", file_id=str(file_id), error=str(exc))
        return None


async def _discard(settings: Any, rel_path: str, check: CommitCheck | None) -> None:
    if check is not None:
        committed = await check()
        if committed is not False:
            # True：其实已落库，对象要留着；None：确认不了，宁可留孤儿对象
            logger.warning("upload_object_kept", path=rel_path, committed=committed)
            return
    try:
        await storage.delete_object(settings, rel_path)
    except Exception as exc:  # noqa: BLE001  补偿清理尽力而为，不掩盖原始异常
        logger.warning("upload_orphan_cleanup_failed", path=rel_path, error=str(exc))


async def discard_uploaded_object(settings: Any, rel_path: str, *, check: CommitCheck | None = None) -> None:
    """写库失败后删掉刚上传的对象，不抛异常。

    `check`：失败发生在发出 COMMIT 之后时传入，确认没落库（返回 False）才删；COMMIT 之前失败的不用查，一定没落库。
    """

    task = asyncio.ensure_future(_discard(settings, rel_path, check))
    _PENDING.add(task)  # 事件循环只弱引用任务：留个强引用，免得被取消的请求走了以后任务被回收
    task.add_done_callback(_PENDING.discard)
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.shield(task)


async def delete_stored_object(settings: Any, rel_path: str, *, file_id: str) -> None:
    """删记录（已提交）之后删对象：任何失败都只记日志，记录已经删了，不能再回 500。"""

    try:
        await storage.delete_object(settings, rel_path)
    except Exception as exc:  # noqa: BLE001  本地存储抛 OSError、MinIO 抛 StorageUnavailableError，都只留孤儿对象
        logger.warning("delete_object_cleanup_failed", file_id=file_id, path=rel_path, error=str(exc))
