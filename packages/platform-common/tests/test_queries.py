from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import String, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from platform_common.queries import IN_CHUNK_SIZE, iter_chunks, scalars_in_chunks


class _Base(DeclarativeBase):
    pass


class _Item(_Base):
    __tablename__ = "items"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)


class _FakeScalarsResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class _FakeSession:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def scalars(self, stmt: Any) -> _FakeScalarsResult:
        self.calls.append(stmt)
        # 从生成的语句参数里取出 IN 列表，原样回显用于校验分片与汇总
        params = stmt.compile().params
        values = next(iter(params.values()))
        return _FakeScalarsResult([f"hit:{v}" for v in values])


def test_iter_chunks_splits_and_handles_empty() -> None:
    assert list(iter_chunks([])) == []
    assert list(iter_chunks([1, 2, 3, 4, 5], chunk_size=2)) == [[1, 2], [3, 4], [5]]
    assert IN_CHUNK_SIZE == 5000


def test_iter_chunks_rejects_non_positive_size() -> None:
    with pytest.raises(ValueError, match="正整数"):
        list(iter_chunks([1], chunk_size=0))


@pytest.mark.asyncio
async def test_scalars_in_chunks_empty_skips_db() -> None:
    session = _FakeSession()
    result = await scalars_in_chunks(session, [], lambda chunk: select(_Item.code).where(_Item.code.in_(chunk)))  # type: ignore[arg-type]
    assert result == []
    assert session.calls == []


@pytest.mark.asyncio
async def test_scalars_in_chunks_merges_multiple_chunks() -> None:
    session = _FakeSession()
    values = [f"k{i}" for i in range(12)]
    result = await scalars_in_chunks(
        session,  # type: ignore[arg-type]
        values,
        lambda chunk: select(_Item.code).where(_Item.code.in_(chunk)),
        chunk_size=5,
    )
    assert len(session.calls) == 3
    assert result == [f"hit:k{i}" for i in range(12)]
