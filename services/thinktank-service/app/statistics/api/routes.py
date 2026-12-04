"""智库统计中心路由：全局统计大盘、单文档动态速览、Excel 统计简报导出。"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from platform_common.actors import Actor
from platform_common.authz import AuthzClient
from platform_common.http_utils import success_json
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.security import (
    SecurityClass,
    classified,
    fetch_scope_levels,
    get_authz_client,
    require_thinktank_permission,
)
from app.core.database import get_db_session
from app.favorites.domain.access import ALL_FAVORITES_SCOPE_RESOURCES, FavoritesAccess
from app.statistics.application.export import export_statistics_excel
from app.statistics.application.export_ppt import export_statistics_ppt
from app.statistics.application.statistics import document_visibility, get_document_detail, get_statistics_overview
from app.statistics.domain.specs import (
    DocVisibility,
    Granularity,
    LibraryKey,
    LibraryScope,
    RangePreset,
    StatisticsQuery,
)

RESOURCE = "thinktank.statistics"
_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_PPTX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
router = APIRouter(prefix="/api/v1/thinktank/statistics", tags=["thinktank-statistics"])


async def get_doc_visibility(
    request: Request,
    client: Annotated[AuthzClient, Depends(get_authz_client)],
) -> DocVisibility:
    """排行榜、文档速览要露出具体文档：按这个人在资料库（含二维范围）、报告库、方案库上的实时授权过滤。
    档位随统计接口的鉴权一并带回（scope_prefixes=thinktank.），不额外请求 IAM。"""

    levels = await fetch_scope_levels(request, client, ALL_FAVORITES_SCOPE_RESOURCES, "list")
    return document_visibility(FavoritesAccess.from_levels(levels))


def statistics_query(
    library: LibraryScope = Query(default="all"),
    granularity: Granularity = Query(default="week"),
    preset: RangePreset = Query(default="30d"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> StatisticsQuery:
    return StatisticsQuery(
        library=library,
        granularity=granularity,
        preset=preset,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def statistics_overview(
    _actor: Annotated[Actor, Depends(require_thinktank_permission(RESOURCE, "list"))],
    session: Annotated[AsyncSession, Depends(get_db_session, scope="function")],
    query: Annotated[StatisticsQuery, Depends(statistics_query)],
    visible: Annotated[DocVisibility, Depends(get_doc_visibility)],
) -> JSONResponse:
    data = await get_statistics_overview(session, query=query, visible=visible)
    return success_json(data)


@router.get("/documents/{library}/{file_id}")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def document_peek(
    library: LibraryKey,
    file_id: uuid.UUID,
    _actor: Annotated[Actor, Depends(require_thinktank_permission(RESOURCE, "list"))],
    session: Annotated[AsyncSession, Depends(get_db_session, scope="function")],
    visible: Annotated[DocVisibility, Depends(get_doc_visibility)],
) -> JSONResponse:
    data = await get_document_detail(session, library=library, file_id=file_id, visible=visible)
    return success_json(data)


def _export_range_tag(query: StatisticsQuery) -> str:
    if query.date_from is not None and query.date_to is not None:
        start_day, end_day = (
            (query.date_from, query.date_to) if query.date_from <= query.date_to else (query.date_to, query.date_from)
        )
        return f"{start_day.isoformat()}_{end_day.isoformat()}"
    return query.preset


@router.get("/export")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def statistics_export(
    actor: Annotated[Actor, Depends(require_thinktank_permission(RESOURCE, "export"))],
    session: Annotated[AsyncSession, Depends(get_db_session, scope="function")],
    query: Annotated[StatisticsQuery, Depends(statistics_query)],
    visible: Annotated[DocVisibility, Depends(get_doc_visibility)],
) -> Response:
    payload = await export_statistics_excel(session, actor=actor, query=query, visible=visible)
    await session.commit()
    filename = f"智库统计简报_{query.library}_{_export_range_tag(query)}.xlsx"
    encoded = quote(filename)
    return Response(
        content=payload,
        media_type=_XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/export-ppt")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def statistics_export_ppt(
    actor: Annotated[Actor, Depends(require_thinktank_permission(RESOURCE, "export"))],
    session: Annotated[AsyncSession, Depends(get_db_session, scope="function")],
    query: Annotated[StatisticsQuery, Depends(statistics_query)],
    visible: Annotated[DocVisibility, Depends(get_doc_visibility)],
) -> Response:
    payload = await export_statistics_ppt(session, actor=actor, query=query, visible=visible)
    await session.commit()
    filename = f"智库统计汇报_{_export_range_tag(query)}.pptx"
    encoded = quote(filename)
    return Response(
        content=payload,
        media_type=_PPTX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
