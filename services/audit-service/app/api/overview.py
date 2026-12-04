"""平台概览与前端页面访问采集路由。"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from platform_common.errors import ApiError, ErrorCode
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.security import (
    classified,
    get_iam_directory_client,
    require_authenticated_actor,
    require_overview_permission,
)
from app.application import overview as overview_app
from app.application import overview_export
from app.core.database import get_db_session
from app.core.http_utils import success_json
from app.core.iam_directory import AuthenticatedActor, IamDirectoryClient
from app.domain.enums import SecurityClass
from app.domain.overview import MODULE_NAME_BY_KEY, validate_overview_dates

router = APIRouter(prefix="/api/v1/audit", tags=["overview"])

_ALLOWED_MODULE_KEYS = frozenset({"all", *MODULE_NAME_BY_KEY})


def _validate_overview_params(
    module_key: str,
    date_from: date | None = None,
    date_to: date | None = None,
) -> None:
    if module_key not in _ALLOWED_MODULE_KEYS:
        raise ApiError("不支持的模块筛选标识", code=ErrorCode.VALIDATION_ERROR, http_status=422)
    validate_overview_dates(date_from, date_to)


class PageVisitReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visit_key: str = Field(min_length=8, max_length=64)
    page_path: str = Field(min_length=1, max_length=255)
    page_title: str = Field(min_length=1, max_length=128)
    module_key: str | None = Field(default=None, max_length=32)
    duration_seconds: int = Field(default=0, ge=0, le=86_400)


@router.post("/visits")
@classified(SecurityClass.AUTHENTICATED)
async def report_page_visit(
    body: PageVisitReportRequest,
    actor: AuthenticatedActor = Depends(require_authenticated_actor),
    session: AsyncSession = Depends(get_db_session, scope="function"),
) -> JSONResponse:
    """记录当前登录员工的页面访问与前台有效停留时长（每访次按 visit_key 幂等刷新）。"""

    result = await overview_app.record_page_visit(
        session,
        actor,
        overview_app.PageVisitInput(
            visit_key=body.visit_key,
            page_path=body.page_path,
            page_title=body.page_title,
            module_key=body.module_key,
            duration_seconds=body.duration_seconds,
        ),
    )
    return success_json(result)


@router.get("/overview")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def get_platform_overview(
    preset: Literal["today", "7d", "30d", "month", "custom"] = Query(default="7d"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    module_key: str = Query(default="all", max_length=32),
    hide_admin: bool = Query(default=True),
    _auth: None = Depends(require_overview_permission("list")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
    iam_client: IamDirectoryClient = Depends(get_iam_directory_client),
) -> JSONResponse:
    _validate_overview_params(module_key, date_from, date_to)
    directory = await iam_client.list_directory_users()
    query = overview_app.OverviewQuery(
        preset=preset,
        date_from=date_from,
        date_to=date_to,
        module_key=module_key,
        hide_admin=hide_admin,
    )
    data = await overview_app.build_overview_dashboard(session, directory, query)
    return success_json(data)


@router.get("/overview/online")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def get_online_users(
    module_key: str = Query(default="all", max_length=32),
    hide_admin: bool = Query(default=True),
    _auth: None = Depends(require_overview_permission("list")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
    iam_client: IamDirectoryClient = Depends(get_iam_directory_client),
) -> JSONResponse:
    _validate_overview_params(module_key)
    directory = await iam_client.list_directory_users()
    data = await overview_app.build_online_users(
        session,
        directory,
        module_key=module_key,
        hide_admin=hide_admin,
    )
    return success_json(data)


@router.get("/overview/users/{user_id}")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def get_employee_footprint(
    user_id: str,
    preset: Literal["today", "7d", "30d", "month", "custom"] = Query(default="7d"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    module_key: str = Query(default="all", max_length=32),
    _auth: None = Depends(require_overview_permission("read")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
    iam_client: IamDirectoryClient = Depends(get_iam_directory_client),
) -> JSONResponse:
    _validate_overview_params(module_key, date_from, date_to)
    directory = await iam_client.list_directory_users()
    query = overview_app.OverviewQuery(
        preset=preset,
        date_from=date_from,
        date_to=date_to,
        module_key=module_key,
    )
    data = await overview_app.build_user_footprint(session, directory, user_id, query)
    return success_json(data)


@router.get("/overview/export")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def export_platform_overview(
    preset: Literal["today", "7d", "30d", "month", "custom"] = Query(default="7d"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    module_key: str = Query(default="all", max_length=32),
    hide_admin: bool = Query(default=True),
    _auth: None = Depends(require_overview_permission("export")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
    iam_client: IamDirectoryClient = Depends(get_iam_directory_client),
) -> Response:
    _validate_overview_params(module_key, date_from, date_to)
    directory = await iam_client.list_directory_users()
    query = overview_app.OverviewQuery(
        preset=preset,
        date_from=date_from,
        date_to=date_to,
        module_key=module_key,
        hide_admin=hide_admin,
    )
    dashboard = await overview_app.build_overview_dashboard(session, directory, query)
    # openpyxl 是同步 CPU 计算，放线程池：本服务只有一个 worker，直接跑会卡住操作日志等所有接口
    content, filename = await asyncio.to_thread(overview_export.export_overview_xlsx, dashboard)
    encoded = quote(filename)
    return Response(
        content=content,
        media_type=overview_export.XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
