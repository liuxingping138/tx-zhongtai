"""政策解读、新增场景候选的仓储查询连真实 PostgreSQL 跑：翻页排序、加锁跳过、按决定补写、按源政策清理。

单测里仓储都是替身，SQL 条件写错、排序不稳、FOR UPDATE SKIP LOCKED 用错只有连库才看得出。
和调度、打标集成测试共用 scheduler_test 库：scripts/scheduler-integration.sh 建库、迁移，
带 SCHEDULER_INTEGRATION=1 跑。
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core.database import SessionLocal, engine
from app.policy.application import scenario_engine, stale_interpretations
from app.policy.domain.candidates import STATUS_ADOPTED, STATUS_PENDING, ScenarioCandidate
from app.policy.domain.models import Interpretation
from app.policy.repositories import interpretations as interpretations_repo
from app.policy.repositories import scenario_candidates as candidates_repo

pytestmark = pytest.mark.skipif(os.environ.get("SCHEDULER_INTEGRATION") != "1", reason="需要独立 scheduler_test 数据库")
NOW = datetime(2026, 11, 1, tzinfo=UTC)
CODE = "01012000"


@pytest_asyncio.fixture(autouse=True)
async def isolated():
    assert engine.url.database == "scheduler_test", "拒绝在业务数据库执行破坏性测试"
    async with SessionLocal() as session:
        await session.execute(delete(Interpretation))
        await session.execute(delete(ScenarioCandidate))
        await session.commit()
    yield
    await engine.dispose()


def _row(key: str, **values: Any) -> Interpretation:
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "relation_key": key,
        "policy_title": "同名政策",
        "version": 1,
        "created_at": NOW,
        "created_by_id": "ai",
        "created_by_name": "AI",
        "updated_at": NOW,
        "updated_by_id": "ai",
        "updated_by_name": "AI",
    }
    return Interpretation(**{**defaults, **values})


async def _candidate(session: Any, key: str, status: str, **values: Any) -> ScenarioCandidate:
    spec = {"key": key, "kind": "新增", "new_level": 1, "level_label": "一级", "scenario_l1": key}
    candidate = (await candidates_repo.ensure(session, [spec], NOW))[key]
    candidate.status = status
    for field, value in values.items():
        setattr(candidate, field, value)
    return candidate


async def test_paging_through_rows_with_the_same_title_neither_repeats_nor_skips() -> None:
    async with SessionLocal() as session:
        session.add_all(_row(f"k{i:02d}", industry_scenario_code=str(i % 3)) for i in range(25))
        await session.commit()
        seen: list[uuid.UUID] = []
        for page in (1, 2, 3):
            items, total = await interpretations_repo.list_items(session, filters={}, page=page, page_size=10)
            assert total == 25
            seen.extend(item.id for item in items)
    assert len(seen) == len(set(seen)) == 25


async def test_unclassified_rows_locked_by_one_worker_are_skipped_by_another() -> None:
    async with SessionLocal() as session:
        session.add_all([_row("a"), _row("b"), _row("c", scenario_state="码表已有")])
        await session.commit()
    async with SessionLocal() as first, SessionLocal() as second:
        taken = await interpretations_repo.unclassified_rows(first, 1)
        rest = await asyncio.wait_for(interpretations_repo.unclassified_rows(second, 10), timeout=5)
        assert len(taken) == 1 and len(rest) == 1 and taken[0].id != rest[0].id
        assert {row.relation_key for row in [*taken, *rest]} == {"a", "b"}  # 已比对过的不取


async def test_only_decided_candidates_with_rows_still_waiting_are_picked_for_reapply() -> None:
    async with SessionLocal() as session:
        stuck = await _candidate(session, "卡住的", STATUS_ADOPTED)
        done = await _candidate(session, "写好的", STATUS_ADOPTED)
        pending = await _candidate(session, "待审的", STATUS_PENDING)
        merged_away = await _candidate(session, "并走的", STATUS_ADOPTED, merged_into=uuid.uuid4())
        session.add_all(
            [
                _row("r1", candidate_id=stuck.id, scenario_state="待审"),
                _row("r2", candidate_id=done.id, scenario_state="已采纳"),
                _row("r3", candidate_id=pending.id, scenario_state="待审"),
                _row("r4", candidate_id=merged_away.id, scenario_state="待审"),
            ]
        )
        await session.commit()
        picked = await candidates_repo.decided_with_waiting_rows(session, 10)
        assert [candidate.id for candidate in picked] == [stuck.id]
        # 别的进程正在补写（或有人正在改判）这个候选：跳过，不排队等锁
        async with SessionLocal() as other:
            assert await asyncio.wait_for(candidates_repo.decided_with_waiting_rows(other, 10), timeout=5) == []


async def test_dropping_ai_rows_keeps_checked_and_edited_ones_and_recounts_candidates() -> None:
    tagged = NOW
    async with SessionLocal() as session:
        candidate = await _candidate(session, "候选", STATUS_PENDING, row_count=2)
        session.add_all(
            [
                _row("ai", source_content_id="c1", tagged_at=tagged, candidate_id=candidate.id, scenario_state="待审"),
                _row("checked", source_content_id="c1", tagged_at=tagged, data_status="人工验证"),
                _row("edited", source_content_id="c1", tagged_at=tagged, updated_at=tagged + timedelta(minutes=1)),
                _row("manual", source_content_id="c1", candidate_id=candidate.id, scenario_state="待审"),
                _row("other-policy", source_content_id="c2", tagged_at=tagged),
            ]
        )
        await session.commit()
        assert await stale_interpretations.drop_untouched_ai_rows(session, ["c1"]) == 1
        await session.commit()
        keys = set(await session.scalars(select(Interpretation.relation_key)))
        assert keys == {"checked", "edited", "manual", "other-policy"}
        await session.refresh(candidate)
        assert candidate.row_count == 1  # 删掉的那行归属的候选重算过


async def test_recount_and_reapply_sweep_run_against_the_real_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    """补写走真实的查询和加锁；码表这一侧用替身。"""

    async with SessionLocal() as session:
        candidate = await _candidate(session, "已采纳", STATUS_ADOPTED, decided_by_name="张三")
        session.add(
            _row(
                "waiting",
                policy_uid="p1",
                candidate_id=candidate.id,
                scenario_state="待审",
                industry_l1="交通行业",
                scenario_l1_name="已采纳",
            )
        )
        await session.commit()

    async def codebook(_method: str, path: str, **kwargs: Any) -> Any:
        if path.endswith("/sync"):
            return [
                {
                    "key": item["key"],
                    "industry_code": "0101",
                    "scenario_code": "2000",
                    "industry_scenario_code": "01012000",
                }
                for item in kwargs["json"]["items"]
            ]
        return []

    monkeypatch.setattr(scenario_engine.internal_clients, "codebook", codebook)
    assert await scenario_engine.reapply_decisions() == 1
    async with SessionLocal() as session:
        row = (await session.scalars(select(Interpretation))).one()
        assert (row.scenario_state, row.industry_scenario_code, row.relation_key) == (
            "已采纳",
            "01012000",
            "p101012000",
        )
    assert await scenario_engine.reapply_decisions() == 0


async def test_need_interpret_report_lists_only_rows_off_the_rule_and_writes_nothing() -> None:
    from io import BytesIO

    from openpyxl import load_workbook

    from app.policy.application import need_interpret_report
    from app.policy.domain.models import BaseTag

    def tag(name: str, types: str, need: str, *, source: str | None = None, is_policy: str = "是") -> BaseTag:
        row = BaseTag(
            id=uuid.uuid4(),
            policy_name=name,
            policy_types=types,
            need_interpret=need,
            source_content_id=source,
            ai_outputs={"是否政策": is_policy},
            version=1,
            created_at=NOW,
            created_by_id="u",
            created_by_name="u",
            updated_at=NOW,
            updated_by_id="u",
            updated_by_name="u",
        )
        row.refresh_hash()
        return row

    async with SessionLocal() as session:
        await session.execute(delete(BaseTag))
        session.add_all(
            [
                tag("对得上", "信息化建设类", "是", source="ok"),
                tag("手填成是", "资金扶持类", "是", source="s1"),
                tag("不是政策", "信息化建设类", "是", source="s2", is_policy="否"),
                tag("手填成否", "信息化建设类", "否", source="s3"),
                tag("没有源ID", "资金扶持类", "是"),
            ]
        )
        session.add_all(
            [
                _row("ai", source_content_id="s1", tagged_at=NOW),
                _row("checked", source_content_id="s1", tagged_at=NOW, data_status="人工验证"),
            ]
        )
        await session.commit()

    content, summary = await need_interpret_report.report()
    rows = list(load_workbook(BytesIO(content)).active.iter_rows(values_only=True))
    by_name = {row[2]: row for row in rows[1:]}
    assert set(by_name) == {"手填成是", "不是政策", "手填成否", "没有源ID"}
    assert by_name["手填成是"][6:] == ("否", None, "2", "1", "删掉 1 行没人核对过的 AI 解读，保留 1 行人工的")
    assert by_name["手填成否"][-1].startswith("重新排进待解读")
    assert by_name["没有源ID"][-1].startswith("没有源政策ID")
    assert summary == {"是 → 否": 3, "否 → 是": 1, "会删的AI解读行": 1, "会重新解读的政策": 1, "对不上的基础标签": 4}
    async with SessionLocal() as session:  # 只读：一行没动
        assert (
            await session.scalars(select(BaseTag.need_interpret).where(BaseTag.policy_name == "手填成是"))
        ).one() == "是"
        await session.execute(delete(BaseTag))
        await session.commit()
