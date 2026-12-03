"""政策不再需要解读（「是否解读」从是改成否）时，清掉它没人核对过的 AI 解读行。

AI 重判类型（aitag.application.tagging）和人工改基础标签（base_tags.update_base_tag）都走这里，口径一致：
人工验证过、改过、手工录入的行留着，只删 AI 写了之后没人动过的。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.policy.application import scenario_engine
from app.policy.domain.models import untouched_ai_row
from app.policy.repositories import interpretations as repo


async def drop_untouched_ai_rows(session: AsyncSession, source_ids: list[str]) -> int:
    """删掉这几条源政策没人核对过的 AI 解读行，重算它们归属的新增场景候选。返回删了几行。"""

    if not source_ids:
        return 0
    grouped = await repo.by_sources_for_update(session, source_ids)
    doomed = [row for rows in grouped.values() for row in rows if untouched_ai_row(row)]
    affected = {row.candidate_id for row in doomed if row.candidate_id is not None}
    for row in doomed:
        await session.delete(row)
    if affected:
        await session.flush()
        await scenario_engine.recount(session, affected)
    return len(doomed)
