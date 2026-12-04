"""验证大集合 IN 查询分片执行，且 FOR UPDATE 查询按主键全局升序分片加锁。"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from platform_common.actors import Actor

from app.aitag.repositories import tagging as tagging_repo
from app.crawlconfig.repositories import sources as sources_repo
from app.policy.domain.models import Source

NOW = datetime(2026, 12, 4, tzinfo=UTC)
ACTOR = Actor(id="u1", name="测试")


class _FakeScalars:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


def _source(uid: uuid.UUID, code: str, rule_id: str = "") -> Source:
    return Source(
        id=uid,
        internal_id=f"iid-{code}",
        site_code=code,
        site_name="某局",
        province_name="北京市",
        city_name="",
        tag="",
        url="",
        crawler_status="未爬",
        online_date="",
        rule_date="",
        rule_id=rule_id,
        version=1,
        created_at=NOW,
    )


async def test_taken_relation_keys_chunks_large_input() -> None:
    chunk_lengths: list[int] = []

    class _Session:
        async def scalars(self, stmt: Any) -> _FakeScalars:
            vals = next(iter(stmt.compile().params.values()))
            chunk_lengths.append(len(vals))
            return _FakeScalars([v for v in vals if v.endswith("1")])

    keys = [f"k{i}" for i in range(8)]
    got = await tagging_repo.taken_relation_keys(_Session(), keys, chunk_size=3)  # type: ignore[arg-type]
    assert len(chunk_lengths) == 3 and max(chunk_lengths) <= 3
    assert got == {"k1"}


async def test_crawlconfig_for_update_queries_chunk_and_preserve_pk_lock_order() -> None:
    # 故意让 site_code 顺序与主键 UUID 顺序相反，验证加锁严格按主键升序
    ids = sorted(uuid.uuid4() for _ in range(5))
    rows_by_id = {
        ids[0]: _source(ids[0], "S5"),
        ids[1]: _source(ids[1], "S4"),
        ids[2]: _source(ids[2], "S3"),
        ids[3]: _source(ids[3], "S2"),
        ids[4]: _source(ids[4], "S1", rule_id="R1"),
    }
    lock_id_batches: list[list[uuid.UUID]] = []

    class _Session:
        async def scalars(self, stmt: Any) -> _FakeScalars:
            sql = str(stmt)
            params = stmt.compile().params
            in_vals = next(v for v in params.values() if isinstance(v, list))
            only_site_rows = "rule_id = :rule_id" in sql
            if "FOR UPDATE" in sql:
                lock_id_batches.append(list(in_vals))
                matched = [rows_by_id[i] for i in sorted(in_vals) if i in rows_by_id]
                if only_site_rows:
                    matched = [r for r in matched if r.rule_id == ""]
                return _FakeScalars(matched)
            if "site_code" in sql:
                return _FakeScalars(
                    [
                        r.id
                        for r in rows_by_id.values()
                        if r.site_code in in_vals and (not only_site_rows or r.rule_id == "")
                    ]
                )
            if "rule_id" in sql:
                return _FakeScalars([r.id for r in rows_by_id.values() if r.rule_id in in_vals])
            if "internal_id" in sql:
                return _FakeScalars([r.internal_id for r in rows_by_id.values() if r.internal_id in in_vals])
            return _FakeScalars([])

        async def scalar(self, stmt: Any) -> int:
            params = stmt.compile().params
            in_vals = next(v for v in params.values() if isinstance(v, list))
            return len({r.site_code for r in rows_by_id.values() if r.site_code in in_vals})

    # 1. site_rows: 分片查 ID，再按全局升序主键分片加锁
    got_rows = await sources_repo.site_rows(_Session(), ["S1", "S2", "S3", "S4", "S5"], ["R1"], chunk_size=2)  # type: ignore[arg-type]
    assert [r.id for r in got_rows] == ids
    assert lock_id_batches == [ids[:2], ids[2:4], ids[4:]]

    # 2. apply_rule_dates: 只处理按网站一行的记录（rule_id == ""），按全局升序主键分片加锁
    lock_id_batches.clear()
    first_dates = {f"S{i}": date(2026, 12, 1) for i in range(1, 6)}
    marked, redated = await sources_repo.apply_rule_dates(
        _Session(),  # type: ignore[arg-type]
        first_dates,
        now=NOW,
        actor=ACTOR,
        chunk_size=2,
    )
    assert lock_id_batches == [ids[:2], ids[2:4]]
    assert marked == ["S2", "S3", "S4", "S5"] and redated == []

    # 3. count_known & taken_internal_ids
    assert await sources_repo.count_known(_Session(), {"S1", "S2", "S3", "S4", "S5"}, chunk_size=2) == 5  # type: ignore[arg-type]
    taken = await sources_repo.taken_internal_ids(_Session(), [f"iid-S{i}" for i in range(1, 6)], chunk_size=2)  # type: ignore[arg-type]
    assert taken == {f"iid-S{i}" for i in range(1, 6)}
