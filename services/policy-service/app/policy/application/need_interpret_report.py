"""列出「是否解读」和规则（fields.need_interpret_for）对不上的基础标签，只读、不改库。

2026-12-02 起「是否解读」按政策类型和「是否政策」自动算、页面只读，但存量里人手填过的值只在有人改类型时才对齐。
这里先列出有哪些、对齐的话各会怎样：变成否的会删掉几行没人核对过的 AI 解读，变成是的会重新排进解读（要花钱）。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from platform_common.clock import format_beijing
from platform_common.xlsx_writer import write_text_xlsx
from sqlalchemy import text

from app.core.database import SessionLocal
from app.policy.domain.fields import need_interpret_for
from app.policy.domain.models import YES
from app.policy.repositories import base_tags as base_tags_repo
from app.policy.repositories import interpretations as interpretations_repo

HEADERS = (
    "基础标签ID",
    "源政策ID",
    "政策名称",
    "政策类型",
    "是否政策",
    "现在的是否解读",
    "按规则应为",
    "解读完成时间",
    "解读行数",
    "其中没人核对过的AI行",
    "对齐后会怎样",
)
COUNT_CHUNK = 1000


def _effect(row: Any, wanted: str, counts: tuple[int, int] | None) -> str:
    if not row.source_content_id:
        return "没有源政策ID，不会被 AI 解读：只改这一格"
    if wanted == YES:
        return "重新排进待解读（会产生模型费用）"
    total, untouched = counts or (0, 0)
    if row.need_interpret != YES:
        return "只改这一格"  # 空值改成否
    if untouched:
        return f"删掉 {untouched} 行没人核对过的 AI 解读，保留 {total - untouched} 行人工的"
    if total:
        return f"不再解读，现有 {total} 行解读都保留（人工核对过或手工录入）"
    return "不再解读（现在没有解读行）"


async def _mismatches(session: Any) -> list[tuple[Any, str]]:
    found: list[tuple[Any, str]] = []
    async for row in base_tags_repo.stream_need_interpret_inputs(session):
        wanted = need_interpret_for(row.policy_types or "", row.is_policy)
        if (row.need_interpret or "") != wanted:
            found.append((row, wanted))
    return found


async def report() -> tuple[bytes, dict[str, int]]:
    """返回 Excel 和摘要。整个过程在只读事务里。"""

    async with SessionLocal() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        mismatches = await _mismatches(session)
        sources = [str(row.source_content_id) for row, _ in mismatches if row.source_content_id]
        counts: dict[str, tuple[int, int]] = {}
        for start in range(0, len(sources), COUNT_CHUNK):
            counts.update(await interpretations_repo.count_by_sources(session, sources[start : start + COUNT_CHUNK]))
        await session.rollback()

    summary: Counter[str] = Counter()
    lines: list[list[str]] = [list(HEADERS)]
    for row, wanted in mismatches:
        row_counts = counts.get(str(row.source_content_id)) if row.source_content_id else None
        total, untouched = row_counts or (0, 0)
        summary[f"{row.need_interpret or '空'} → {wanted}"] += 1
        effect = _effect(row, wanted, row_counts)
        if effect.startswith("删掉"):
            summary["会删的AI解读行"] += untouched
        if effect.startswith("重新排进"):
            summary["会重新解读的政策"] += 1
        lines.append(
            [
                str(row.id),
                str(row.source_content_id or ""),
                row.policy_name or "",
                row.policy_types or "",
                row.is_policy or "",
                row.need_interpret or "",
                wanted,
                format_beijing(row.interpreted_at) if row.interpreted_at else "",
                str(total),
                str(untouched),
                effect,
            ]
        )
    summary["对不上的基础标签"] = len(mismatches)
    return write_text_xlsx("是否解读对不上规则", lines, column_count=len(HEADERS)), dict(summary)
