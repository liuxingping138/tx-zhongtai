from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends, Request
from platform_common.authz import AuthzClient
from platform_common.errors import UnauthenticatedError
from platform_common.internal_calls import verify_internal_caller
from platform_common.request_context import get_request_id
from platform_common.route_audit import mark_permission_dependency
from platform_common.service_authz import cached_authz_client

from app.core.config import Settings, get_settings
from app.core.iam_directory import AuthenticatedActor, IamDirectoryClient, cached_iam_directory_client
from app.domain.enums import SecurityClass

AUDIT_RESOURCE = "system.audit"
OVERVIEW_RESOURCE = "overview.dashboard"


def classified(security_class: SecurityClass) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        func.__security_class__ = security_class  # type: ignore[attr-defined]  # 函数对象上挂自定义标记，mypy 不认识这个属性
        return func

    return decorator


def require_internal_caller(request: Request, settings: Settings) -> str:
    return verify_internal_caller(request, settings.internal_caller_secrets)


def get_authz_client(settings: Annotated[Settings, Depends(get_settings)]) -> AuthzClient:
    return cached_authz_client(
        base_url=settings.iam_base_url,
        service_name="audit-service",
        service_secret=settings.iam_service_secret,
        timeout_seconds=settings.iam_authorize_timeout_seconds,
    )


def get_iam_directory_client(settings: Annotated[Settings, Depends(get_settings)]) -> IamDirectoryClient:
    return cached_iam_directory_client(
        base_url=settings.iam_base_url,
        service_name="audit-service",
        service_secret=settings.iam_service_secret,
        timeout_seconds=settings.iam_authorize_timeout_seconds,
    )


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        raise UnauthenticatedError()
    return header[7:].strip()


async def require_authenticated_actor(
    request: Request,
    client: Annotated[IamDirectoryClient, Depends(get_iam_directory_client)],
) -> AuthenticatedActor:
    _ = get_request_id()
    return await client.authenticate(_bearer_token(request))


def require_audit_permission(action: str) -> Callable[..., Any]:
    async def dependency(
        request: Request,
        client: Annotated[AuthzClient, Depends(get_authz_client)],
    ) -> None:
        _ = get_request_id()
        await client.authorize(access_token=_bearer_token(request), resource=AUDIT_RESOURCE, action=action)

    return mark_permission_dependency(dependency, resource=AUDIT_RESOURCE, action=action)


def require_overview_permission(action: str) -> Callable[..., Any]:
    async def dependency(
        request: Request,
        client: Annotated[AuthzClient, Depends(get_authz_client)],
    ) -> None:
        _ = get_request_id()
        await client.authorize(access_token=_bearer_token(request), resource=OVERVIEW_RESOURCE, action=action)

    return mark_permission_dependency(dependency, resource=OVERVIEW_RESOURCE, action=action)
