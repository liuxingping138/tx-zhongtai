"""分片执行大集合 IN (...) 查询的工具，避开 PostgreSQL/asyncpg 32,767 绑定参数上限。"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

IN_CHUNK_SIZE = 5000


def iter_chunks[T](values: Iterable[T], *, chunk_size: int = IN_CHUNK_SIZE) -> Iterator[list[T]]:
    """按固定大小切分可迭代对象；输入为空时不产出分片。"""

    if chunk_size <= 0:
        raise ValueError("chunk_size 必须为正整数")
    items = list(values)
    for start in range(0, len(items), chunk_size):
        yield items[start : start + chunk_size]


async def scalars_in_chunks[T](
    session: AsyncSession,
    values: Iterable[T],
    build_stmt: Callable[[list[T]], Select[Any]],
    *,
    chunk_size: int = IN_CHUNK_SIZE,
) -> list[Any]:
    """把大集合按 chunk_size 分片执行 ``session.scalars(build_stmt(chunk))`` 并合并结果。

    调用方若要加 ``FOR UPDATE`` 行锁，应先用本函数不加锁取回主键并排序去重，
    再按排序后的主键分片 ``order_by(pk).with_for_update()``，保持全局主键加锁顺序防死锁。
    """

    rows: list[Any] = []
    for chunk in iter_chunks(values, chunk_size=chunk_size):
        rows.extend((await session.scalars(build_stmt(chunk))).all())
    return rows
