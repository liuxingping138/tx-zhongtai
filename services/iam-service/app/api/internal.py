from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from platform_common.errors import DependencyUnavailableError, PermissionDeniedError
from platform_common.internal_calls import verify_internal_caller
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import AuthenticateRequest, AuthorizeRequest, DepartmentMembersRequest, UserDepartmentsRequest
from app.api.security import classified, principal_from_access_token
from app.application import departments, directory, outbox_delivery
from app.application.authorization import audit_service_denial, authorize_access_context
from app.application.network_access import assert_network_allowed
from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.core.http_utils import success_json
from app.core.jwt_keys import build_jwks, ensure_jwt_keys
from app.core.redis_client import redis_client
from app.domain.enums import SecurityClass

router = APIRouter(prefix="/internal/v1", tags=["internal"])


def require_internal_caller(request: Request, settings: Settings) -> str:
    return verify_internal_caller(request, settings.internal_caller_secrets)


@router.get("/jwks")
@classified(SecurityClass.INTERNAL)
async def jwks(settings: Settings = Depends(get_settings)) -> JSONResponse:
    meta = ensure_jwt_keys(settings.jwt_keys_path, allow_generate=settings.allow_generate_jwt_keys)
    return JSONResponse(build_jwks(settings.jwt_keys_path, meta))


@router.post("/authorize")
@classified(SecurityClass.INTERNAL)
async def authorize(
    body: AuthorizeRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session, scope="function"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    caller = require_internal_caller(request, settings)
    try:
        async with asyncio.timeout(settings.authorize_deadline_seconds):
            principal = await principal_from_access_token(body.access_token, session, settings)
            data = await authorize_access_context(
                session,
                principal.user,
                body.resource,
                body.action,
                scope_prefixes=body.scope_prefixes,
            )
            if not data["allowed"]:
                await audit_service_denial(redis_client, principal.user, data, caller)
            else:
                # 权限够了再看网络：限定公司网络的模块（智库），
                # 不在公司网络又没有这个人的有效白名单就回 403 NETWORK_DENIED。
                await assert_network_allowed(session, settings, principal.user.id, body.resource, body.client_ip)
    except TimeoutError as exc:
        # 调用方此时已经按 503 放弃了；不再占着主池连接排队，免得一阵并发过后积压几十秒才恢复。
        raise DependencyUnavailableError("鉴权服务繁忙，请稍后重试") from exc
    return success_json(data)


@router.post("/authenticate")
@classified(SecurityClass.INTERNAL)
async def authenticate(
    body: AuthenticateRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session, scope="function"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    require_internal_caller(request, settings)
    principal = await principal_from_access_token(body.access_token, session, settings)
    if principal.user.must_change_password:
        raise PermissionDeniedError("请先修改初始密码后再使用系统")
    return success_json(
        {
            "user_id": str(principal.user.id),
            "username": principal.user.username,
            "display_name": principal.user.display_name,
            "session_id": str(principal.session.id),
        }
    )


DIRECTORY_CALLERS = frozenset({"audit-service"})
# 组织架构部门树（不含员工与角色信息）：审计筛选与智库报告库交付部门共用。
DEPARTMENT_OPTIONS_CALLERS = frozenset({"audit-service", "thinktank-service"})


@router.get("/users/directory")
@classified(SecurityClass.INTERNAL)
async def users_directory(
    request: Request,
    session: AsyncSession = Depends(get_db_session, scope="function"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    # 全员名录（角色、是否超管、最近登录）只给平台概览用，其他服务即使带着合法内部密钥也不给
    if require_internal_caller(request, settings) not in DIRECTORY_CALLERS:
        raise PermissionDeniedError("这个服务不能读取用户名录")
    return success_json({"items": await directory.list_user_directory(session)})


@router.post("/users/departments")
@classified(SecurityClass.INTERNAL)
async def users_departments(
    body: UserDepartmentsRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session, scope="function"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """操作日志、登录日志显示操作人部门：{用户 id: 部门完整路径}，没分配部门的不返回。只给审计服务。"""

    if require_internal_caller(request, settings) not in DIRECTORY_CALLERS:
        raise PermissionDeniedError("这个服务不能读取用户部门")
    return success_json({"items": await departments.names_for_users(session, body.user_ids)})


@router.get("/departments")
@classified(SecurityClass.INTERNAL)
async def department_options(
    request: Request,
    session: AsyncSession = Depends(get_db_session, scope="function"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """部门树（含停用的）：供审计按部门筛选和智库报告库选择交付部门。"""

    if require_internal_caller(request, settings) not in DEPARTMENT_OPTIONS_CALLERS:
        raise PermissionDeniedError("这个服务不能读取部门")
    return success_json({"items": await departments.options(session)})


@router.post("/departments/members")
@classified(SecurityClass.INTERNAL)
async def department_members(
    body: DepartmentMembersRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session, scope="function"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """操作日志按部门筛选：这些部门（连同下级）里的账号 id，含已删除的。只给审计服务。"""

    if require_internal_caller(request, settings) not in DIRECTORY_CALLERS:
        raise PermissionDeniedError("这个服务不能读取部门成员")
    user_ids = await departments.member_ids(session, body.department_ids, include_none=body.include_none)
    return success_json({"user_ids": user_ids})


@router.get("/outbox/metrics")
@classified(SecurityClass.INTERNAL)
async def outbox_metrics(
    request: Request,
    session: AsyncSession = Depends(get_db_session, scope="function"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    require_internal_caller(request, settings)
    return success_json(await outbox_delivery.metrics(session))
