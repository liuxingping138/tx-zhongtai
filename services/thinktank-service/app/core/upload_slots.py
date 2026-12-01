"""上传（资料库、报告库、方案库）同时最多处理几个。

上传的文件整份读进内存（最大 `THINKTANK_UPLOAD_MAX_BYTES`，50MB），签名时还要整份算一次 SHA-256。
几个大文件同时上传，加上预览转码（soffice / gs，见 `preview_slots`）会撑破 `THINKTANK_MEM_LIMIT`（1536m），
被 OOM 杀掉时整个服务重启、所有在途请求一起失败。超过名额的请求排队：请求体留在连接上还没读，不占内存。
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

MAX_UPLOADS = 3
_SEMAPHORE = asyncio.Semaphore(MAX_UPLOADS)


@contextlib.asynccontextmanager
async def hold() -> AsyncIterator[None]:
    async with _SEMAPHORE:
        yield
