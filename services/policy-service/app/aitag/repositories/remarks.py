"""基础标签备注的批量修复（一次性数据修复用）。"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.policy.domain.models import BaseTag


async def stream_matching(session: AsyncSession, pattern: str, chunk: int = 5000) -> AsyncIterator[Any]:
    """备注匹配这个 PostgreSQL 正则的基础标签，逐批读：几百万行不一次装进内存。"""

    result = await session.stream(
        select(
            BaseTag.id,
            BaseTag.source_content_id,
            BaseTag.policy_name,
            BaseTag.remark,
            BaseTag.opportunity_at,
        )
        .where(BaseTag.source_content_id.is_not(None), BaseTag.remark.op("~")(pattern))
        .order_by(BaseTag.id)
        .execution_options(yield_per=chunk)
    )
    async for row in result:
        yield row


async def rewrite_remark(session: AsyncSession, tag_id: uuid.UUID, old: str, new: str) -> bool:
    """备注还是 old 才改成 new，版本号加 1（有人正开着这条在编辑，保存时才会提示「被改过」）。
    读完之后备注又被改过的不动，返回 False。不动更新时间和内容哈希，和打标写失败说明一样。"""

    result = cast(
        CursorResult[Any],
        await session.execute(
            update(BaseTag)
            .where(BaseTag.id == tag_id, BaseTag.remark == old)
            .values(remark=new, version=BaseTag.version + 1)
        ),
    )
    return result.rowcount == 1
