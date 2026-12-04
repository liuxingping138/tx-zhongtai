"""调用 iam-service 内部接口校验普通登录令牌与获取员工目录。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from http import HTTPStatus
from typing import Any

import httpx
from platform_common.errors import DependencyUnavailableError, ErrorCode, PermissionDeniedError, UnauthenticatedError
from platform_common.logging_setup import get_logger

logger = get_logger("audit_service.iam_directory")


def _caller_rejected(response: httpx.Response) -> bool:
    try:
        body: Any = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("code") == ErrorCode.INTERNAL_CALLER_REJECTED


def _error_message(response: httpx.Response) -> str | None:
    try:
        body: Any = response.json()
    except ValueError:
        return None
    if isinstance(body, dict):
        message = body.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    return None


@dataclass(frozen=True)
class AuthenticatedActor:
    user_id: str
    username: str
    display_name: str
    session_id: str


@dataclass(frozen=True)
class DirectoryUser:
    id: str
    username: str
    display_name: str
    status: str
    roles: tuple[str, ...]
    is_admin: bool
    last_login_at: datetime | None
    last_seen_at: datetime | None
    active_sessions: int


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class IamDirectoryClient:
    def __init__(
        self,
        *,
        base_url: str,
        service_name: str,
        service_secret: str,
        timeout_seconds: float = 2.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._service_name = service_name
        self._service_secret = service_secret
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            "X-Internal-Service": self._service_name,
            "X-Internal-Token": self._service_secret,
        }

    async def authenticate(self, access_token: str) -> AuthenticatedActor:
        try:
            response = await self._client.post(
                "/internal/v1/authenticate",
                json={"access_token": access_token},
                headers=self._headers(),
            )
        except httpx.HTTPError as exc:
            raise DependencyUnavailableError("身份服务暂时不可用") from exc

        if response.status_code == HTTPStatus.UNAUTHORIZED:
            if _caller_rejected(response):
                # 本服务的内部密钥配错了：当成「用户未登录」前端会掉登录，真正原因被藏起来（同 platform_common.authz）
                logger.error("iam_internal_caller_rejected")
                raise DependencyUnavailableError("身份服务拒绝了本服务的内部调用凭据")
            raise UnauthenticatedError()
        if response.status_code == HTTPStatus.FORBIDDEN:
            message = _error_message(response)
            raise PermissionDeniedError(message) if message else PermissionDeniedError()
        if not response.is_success:
            logger.error("iam_authenticate_failed", status=response.status_code)
            raise DependencyUnavailableError("身份服务暂时不可用")

        data = response.json().get("data") or {}
        return AuthenticatedActor(
            user_id=str(data.get("user_id") or ""),
            username=str(data.get("username") or ""),
            display_name=str(data.get("display_name") or ""),
            session_id=str(data.get("session_id") or ""),
        )

    async def list_directory_users(self) -> list[DirectoryUser]:
        try:
            response = await self._client.get("/internal/v1/users/directory", headers=self._headers())
        except httpx.HTTPError as exc:
            raise DependencyUnavailableError("身份服务暂时不可用") from exc

        if not response.is_success:
            logger.error("iam_directory_failed", status=response.status_code)
            raise DependencyUnavailableError("身份服务暂时不可用")

        raw_items = (response.json().get("data") or {}).get("items") or []
        result: list[DirectoryUser] = []
        for item in raw_items:
            raw_roles = item.get("roles") or []
            role_names = tuple(str(r.get("name")) for r in raw_roles if isinstance(r, dict) and r.get("name"))
            result.append(
                DirectoryUser(
                    id=str(item.get("id") or ""),
                    username=str(item.get("username") or ""),
                    display_name=str(item.get("display_name") or item.get("username") or ""),
                    status=str(item.get("status") or "active"),
                    roles=role_names,
                    is_admin=bool(item.get("is_admin")),
                    last_login_at=_parse_iso(item.get("last_login_at")),
                    last_seen_at=_parse_iso(item.get("last_seen_at")),
                    active_sessions=int(item.get("active_sessions") or 0),
                )
            )
        return result

    async def department_names(self, user_ids: list[str]) -> dict[str, str]:
        """{用户 id: 部门完整路径}，操作日志显示操作人部门用。

        部门只是辅助信息：身份服务连不上、出错时返回空，日志照常显示（部门列空着），不让整页 503。
        """

        wanted = [item for item in dict.fromkeys(user_ids) if item]
        if not wanted:
            return {}
        try:
            response = await self._client.post(
                "/internal/v1/users/departments", json={"user_ids": wanted}, headers=self._headers()
            )
        except httpx.HTTPError as exc:
            logger.warning("iam_departments_unavailable", error=str(exc))
            return {}
        if not response.is_success:
            logger.warning("iam_departments_failed", status=response.status_code)
            return {}
        items = (response.json().get("data") or {}).get("items") or {}
        return {str(key): str(value) for key, value in items.items() if value} if isinstance(items, dict) else {}

    async def department_tree(self) -> list[dict[str, Any]]:
        """操作日志按部门筛选的下拉：整棵部门树（id、parent_id、name、path、status）。"""

        response = await self._internal("GET", "/internal/v1/departments", None)
        items = (response.json().get("data") or {}).get("items") or []
        return [item for item in items if isinstance(item, dict)]

    async def department_member_ids(self, department_ids: list[str], *, include_none: bool) -> list[str]:
        """这些部门（连同下级）里的账号 id，含已删除的；include_none 连没分配部门的一起。

        和显示部门不同，筛选拿不到结果不能装作没筛（会把全部日志当成这个部门的），所以连不上就报 503。
        """

        body = {"department_ids": department_ids, "include_none": include_none}
        response = await self._internal("POST", "/internal/v1/departments/members", body)
        ids = (response.json().get("data") or {}).get("user_ids") or []
        return [str(item) for item in ids if item]

    async def _internal(self, method: str, path: str, body: dict[str, Any] | None) -> httpx.Response:
        try:
            response = await self._client.request(method, path, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise DependencyUnavailableError("身份服务暂时不可用，不能按部门筛选") from exc
        if not response.is_success:
            logger.error("iam_department_call_failed", path=path, status=response.status_code)
            raise DependencyUnavailableError("身份服务暂时不可用，不能按部门筛选")
        return response


@lru_cache(maxsize=4)
def cached_iam_directory_client(
    *,
    base_url: str,
    service_name: str,
    service_secret: str,
    timeout_seconds: float,
) -> IamDirectoryClient:
    return IamDirectoryClient(
        base_url=base_url,
        service_name=service_name,
        service_secret=service_secret,
        timeout_seconds=timeout_seconds,
    )
