"""政策不再需要解读时只删 AI 写了之后没人动过的解读行，人工核对过、改过、手工录入的留着。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from app.policy.application import stale_interpretations
from app.policy.domain.models import untouched_ai_row

TAGGED = datetime(2026, 10, 1, tzinfo=UTC)


def _row(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "data_status": "待验证",
        "tagged_at": TAGGED,
        "updated_at": TAGGED,
        "source_content_id": "c1",
        "candidate_id": None,
        **overrides,
    }
    return SimpleNamespace(**values)


def test_only_rows_nobody_touched_after_ai_count_as_untouched() -> None:
    assert untouched_ai_row(_row())  # type: ignore[arg-type]
    assert not untouched_ai_row(_row(data_status="人工验证"))  # type: ignore[arg-type]
    assert not untouched_ai_row(_row(updated_at=TAGGED + timedelta(minutes=1)))  # type: ignore[arg-type]
    assert not untouched_ai_row(_row(tagged_at=None))  # type: ignore[arg-type]  手工录入
    assert not untouched_ai_row(_row(source_content_id=None))  # type: ignore[arg-type]


async def test_drop_deletes_untouched_rows_and_recounts_their_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    candidate = uuid.uuid4()
    ai_row, verified = _row(candidate_id=candidate), _row(data_status="人工验证", candidate_id=uuid.uuid4())
    deleted: list[Any] = []
    recounted: list[set[Any]] = []

    class Session:
        async def delete(self, row: Any) -> None:
            deleted.append(row)

        async def flush(self) -> None:
            return None

    async def by_sources(_session: Any, ids: list[str]) -> dict[str, list[Any]]:
        return {"c1": [ai_row, verified]} if "c1" in ids else {}

    async def recount(_session: Any, ids: Any) -> None:
        recounted.append(set(ids))

    monkeypatch.setattr(stale_interpretations.repo, "by_sources_for_update", by_sources)
    monkeypatch.setattr(stale_interpretations.scenario_engine, "recount", recount)
    assert await stale_interpretations.drop_untouched_ai_rows(Session(), ["c1"]) == 1  # type: ignore[arg-type]
    assert deleted == [ai_row] and recounted == [{candidate}]
    assert await stale_interpretations.drop_untouched_ai_rows(Session(), []) == 0  # type: ignore[arg-type]


def test_sql_and_python_versions_of_untouched_agree() -> None:
    """删之前在 Python 里判断、核对报告在 SQL 里数：两处条件写法要一样。"""

    from sqlalchemy.dialects import postgresql

    from app.policy.domain.models import untouched_ai_condition

    sql = str(untouched_ai_condition().compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    for part in ("data_status = '待验证'", "tagged_at IS NOT NULL", "updated_at <= ", "source_content_id IS NOT NULL"):
        assert part in sql
