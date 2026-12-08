"""清理旧「AI 市场机会失败」说明：规则是纯函数；读写流程用仓储替身，真库上的正则预筛在集成环境核对。"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from typing import Any

import pytest
from openpyxl import load_workbook

from app.aitag.application import remark_cleanup
from app.aitag.domain.remark_cleanup import SQL_PATTERN, clean_remark
from app.aitag.domain.rules import OPPORTUNITY_FAILED, drop_notes

OLD_NOTE = f"{OPPORTUNITY_FAILED}：信息技术/智慧政务：返回格式不对；交通运输/智慧交通：没有返回这一组的市场机会"
DONE = datetime(2026, 12, 1, 2, tzinfo=UTC)


def test_old_note_is_merged_back_so_a_later_retry_drops_it_whole() -> None:
    result = clean_remark(f"人工备注；{OLD_NOTE}；AI 解读失败：限流", opportunity_done=True)
    assert result.remark == (
        f"人工备注；{OPPORTUNITY_FAILED}：信息技术/智慧政务：返回格式不对 / 交通运输/智慧交通：没有返回这一组的市场机会"
        "；AI 解读失败：限流"
    )
    assert (result.merged, result.dropped, result.kept) == (1, 0, 0)
    assert drop_notes(result.remark, (OPPORTUNITY_FAILED,)) == "人工备注；AI 解读失败：限流"


def test_orphan_fragments_are_dropped_only_after_the_opportunity_step_is_redone() -> None:
    orphan = "人工备注；交通运输/智慧交通：没有返回这一组的市场机会"
    done = clean_remark(orphan, opportunity_done=True)
    assert (done.remark, done.dropped, done.changed) == ("人工备注", 1, True)
    waiting = clean_remark(orphan, opportunity_done=False)
    assert (waiting.remark, waiting.kept, waiting.changed) == (orphan, 1, False)


def test_stale_fragment_before_a_newer_note_is_dropped_and_the_newer_one_kept() -> None:
    remark = f"甲/乙：旧原因；{OPPORTUNITY_FAILED}：丙/丁：新原因；戊/己：新原因二"
    result = clean_remark(remark, opportunity_done=True)
    assert result.remark == f"{OPPORTUNITY_FAILED}：丙/丁：新原因 / 戊/己：新原因二"
    assert (result.merged, result.dropped) == (1, 1)


@pytest.mark.parametrize(
    "remark",
    [
        "",
        "人工备注",
        f"{OPPORTUNITY_FAILED}：信息技术/智慧政务：返回格式不对",
        f"{OPPORTUNITY_FAILED}：信息技术/智慧政务：返回格式不对 / 交通运输/智慧交通：超时",
        "AI 解读失败：限流；领导关注",
    ],
)
def test_remarks_without_old_fragments_are_left_alone(remark: str) -> None:
    result = clean_remark(remark, opportunity_done=True)
    assert result.remark == remark
    assert not (result.merged or result.dropped or result.kept)


def test_sql_prefilter_catches_every_remark_the_rule_would_touch() -> None:
    """库里先用 SQL_PATTERN 预筛：漏筛的行规则再对也改不到。Python 的 re 和 PostgreSQL 在这个写法上一致。"""

    pattern = re.compile(SQL_PATTERN)
    for remark in (OLD_NOTE, "人工备注；交通运输/智慧交通：超时", "甲/乙：旧原因"):
        assert pattern.search(remark)
    for remark in (f"{OPPORTUNITY_FAILED}：信息技术/智慧政务：返回格式不对", "人工备注"):
        assert not pattern.search(remark)


class _Session:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def execute(self, statement: Any) -> None:
        self.log.append(str(statement))

    async def rollback(self) -> None:
        self.log.append("rollback")

    async def commit(self) -> None:
        self.log.append("commit")


def _row(remark: str, opportunity_at: datetime | None) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(), source_content_id="c1", policy_name="政策甲", remark=remark, opportunity_at=opportunity_at
    )


@pytest.fixture
def rows(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {
        "rows": [
            _row(f"人工备注；{OLD_NOTE}", DONE),
            _row("交通运输/智慧交通：超时", None),
            _row("甲/乙：旧原因", DONE),
        ],
        "log": [],
        "written": [],
        "conflict": set(),
    }

    async def stream_matching(_session: Any, pattern: str) -> Any:
        assert pattern == SQL_PATTERN
        for row in state["rows"]:
            yield row

    async def rewrite_remark(_session: Any, tag_id: uuid.UUID, old: str, new: str) -> bool:
        if tag_id in state["conflict"]:
            return False
        state["written"].append((tag_id, old, new))
        return True

    monkeypatch.setattr(remark_cleanup.repo, "stream_matching", stream_matching)
    monkeypatch.setattr(remark_cleanup.repo, "rewrite_remark", rewrite_remark)
    monkeypatch.setattr(remark_cleanup, "SessionLocal", lambda: _Session(state["log"]))
    return state


async def test_preview_reads_only_and_writes_nothing(rows: dict[str, Any]) -> None:
    content, summary = await remark_cleanup.run(apply=False)

    assert rows["written"] == []
    assert rows["log"] == ["SET TRANSACTION READ ONLY", "rollback"]
    assert summary["涉及的基础标签"] == 3 and summary["要改"] == 2 and summary["残段没动"] == 1
    sheet = load_workbook(BytesIO(content)).active
    assert sheet is not None
    lines = list(sheet.iter_rows(values_only=True))
    assert lines[0] == remark_cleanup.HEADERS and len(lines) == 4
    assert lines[2][6] == "残段 1 段没动（市场机会还没重做完）"


async def test_apply_writes_changed_rows_and_skips_ones_edited_meanwhile(rows: dict[str, Any]) -> None:
    first, _, third = rows["rows"]
    rows["conflict"].add(third.id)

    content, summary = await remark_cleanup.run(apply=True)

    assert [(tag_id, old) for tag_id, old, _ in rows["written"]] == [(first.id, first.remark)]
    assert summary["已写回"] == 1 and summary[remark_cleanup.SKIPPED] == 1
    assert "commit" in rows["log"]
    sheet = load_workbook(BytesIO(content)).active
    assert sheet is not None
    assert list(sheet.iter_rows(values_only=True))[3][6] == f"删掉残段 1 段；{remark_cleanup.SKIPPED}"
