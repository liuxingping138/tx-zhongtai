"""清理基础标签备注里旧的「AI 市场机会失败」说明，规则在 app.aitag.domain.remark_cleanup。

默认只读：列出每行改前、改后，不改库。apply=True 才写回，分批提交；读完之后备注又被改过的跳过。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from platform_common.clock import format_beijing
from platform_common.xlsx_writer import write_text_xlsx
from sqlalchemy import text

from app.aitag.domain.remark_cleanup import SQL_PATTERN, Cleanup, clean_remark
from app.aitag.repositories import remarks as repo
from app.core.database import SessionLocal

HEADERS = ("基础标签ID", "源政策ID", "政策名称", "市场机会完成时间", "改前备注", "改后备注", "处理")
APPLY_CHUNK = 500
SKIPPED = "跳过：备注刚被改过"


def _actions(result: Cleanup) -> list[str]:
    actions = []
    if result.merged:
        actions.append(f"接回失败说明 {result.merged} 段")
    if result.dropped:
        actions.append(f"删掉残段 {result.dropped} 段")
    if result.kept:
        actions.append(f"残段 {result.kept} 段没动（市场机会还没重做完）")
    return actions


async def _plans() -> list[tuple[Any, Cleanup]]:
    plans: list[tuple[Any, Cleanup]] = []
    async with SessionLocal() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        async for row in repo.stream_matching(session, SQL_PATTERN):
            result = clean_remark(row.remark, opportunity_done=row.opportunity_at is not None)
            if result.merged or result.dropped or result.kept:
                plans.append((row, result))
        await session.rollback()
    return plans


async def _apply(plans: list[tuple[Any, Cleanup]]) -> set[Any]:
    """写回要改的行，返回因备注刚被改过而跳过的 ID。"""

    skipped: set[Any] = set()
    changes = [(row, result) for row, result in plans if result.changed]
    for start in range(0, len(changes), APPLY_CHUNK):
        async with SessionLocal() as session:
            for row, result in changes[start : start + APPLY_CHUNK]:
                if not await repo.rewrite_remark(session, row.id, row.remark, result.remark):
                    skipped.add(row.id)
            await session.commit()
    return skipped


async def run(*, apply: bool) -> tuple[bytes, dict[str, int]]:
    """返回 Excel 和摘要。"""

    plans = await _plans()
    skipped = await _apply(plans) if apply else set()
    summary: Counter[str] = Counter()
    lines: list[list[str]] = [list(HEADERS)]
    for row, result in plans:
        actions = _actions(result)
        if row.id in skipped:
            actions.append(SKIPPED)
            summary[SKIPPED] += 1
        elif result.changed:
            summary["已写回" if apply else "要改"] += 1
        summary["接回失败说明"] += bool(result.merged)
        summary["删掉残段"] += bool(result.dropped)
        summary["残段没动"] += bool(result.kept)
        lines.append(
            [
                str(row.id),
                str(row.source_content_id or ""),
                row.policy_name or "",
                format_beijing(row.opportunity_at) if row.opportunity_at else "",
                row.remark,
                result.remark,
                "；".join(actions),
            ]
        )
    summary["涉及的基础标签"] = len(plans)
    return write_text_xlsx("市场机会失败说明清理", lines, column_count=len(HEADERS)), dict(summary)
