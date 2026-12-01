"""智库统计 5 页汇报 PPT 导出编排。"""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any

from platform_common.actors import Actor
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.audit_emit import enqueue_event
from app.statistics.application.ppt_slides import build_knowledge_slide, build_overview_slide
from app.statistics.application.ppt_slides_activity import build_ranking_slide, build_trend_slide
from app.statistics.application.ppt_slides_libraries import build_reports_proposals_slide
from app.statistics.application.ppt_theme import new_presentation
from app.statistics.application.statistics import get_ppt_statistics_bundle
from app.statistics.domain.specs import DocVisibility, StatisticsQuery, visible_to_all


def build_presentation_bytes(data: dict[str, Any]) -> bytes:
    """将聚合后的三库统计结果渲染为 5 页 16:9 原生可编辑 PowerPoint 二进制流。"""

    prs = new_presentation()
    build_overview_slide(prs, data)
    build_knowledge_slide(prs, data)
    build_reports_proposals_slide(prs, data)
    build_trend_slide(prs, data)
    build_ranking_slide(prs, data)
    buf = BytesIO()
    prs.save(buf)
    return buf.getvalue()


async def export_statistics_ppt(
    session: AsyncSession,
    *,
    actor: Actor,
    query: StatisticsQuery,
    visible: DocVisibility = visible_to_all,
) -> bytes:
    bundle = await get_ppt_statistics_bundle(session, query=query, visible=visible)
    payload = await asyncio.to_thread(build_presentation_bytes, bundle)
    await enqueue_event(
        session,
        event_type="thinktank.statistics.exported",
        actor=actor,
        changes={
            "format": "pptx",
            "library": "all",
            "granularity": query.granularity,
            "preset": query.preset,
            "date_from": query.date_from.isoformat() if query.date_from else None,
            "date_to": query.date_to.isoformat() if query.date_to else None,
        },
    )
    return payload
