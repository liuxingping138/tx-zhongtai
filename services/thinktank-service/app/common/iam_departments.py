"""从 iam-service 实时拉取公司组织架构部门（/internal/v1/departments），供报告库「交付部门」下拉与写校验使用。"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from platform_common.errors import DependencyUnavailableError
from platform_common.internal_calls import internal_headers
from platform_common.logging_setup import get_logger

logger = get_logger(__name__)

# 与 iam-service domain/departments.py 保持同一套路径分隔写法：「一级 / 二级」「一级/二级」「一级>二级」都认。
_PATH_SEPARATORS = re.compile(r"\s*[/／>＞]\s*")
_FAIL_BACKOFF_SECONDS = 10.0
_fail_until: dict[str, float] = {}
_last_good: dict[str, list[OrgDepartment]] = {}
_HTTP_LIMITS = httpx.Limits(max_keepalive_connections=10, max_connections=20)
_client: httpx.AsyncClient | None = None
_client_factory: Any = None


@dataclass(frozen=True, slots=True)
class OrgDepartment:
    id: str
    parent_id: str | None
    name: str
    path: str
    active: bool


class IamDepartmentSettings(Protocol):
    iam_base_url: str
    iam_service_secret: str
    iam_authorize_timeout_seconds: float


def _get_client() -> httpx.AsyncClient:
    global _client, _client_factory  # noqa: PLW0603  进程级连接池复用，lifespan 关闭时释放
    if _client is None or _client.is_closed or _client_factory is not httpx.AsyncClient:
        _client = httpx.AsyncClient(limits=_HTTP_LIMITS)
        _client_factory = httpx.AsyncClient
    return _client


async def close_iam_departments_client() -> None:
    global _client, _client_factory  # noqa: PLW0603  lifespan 关闭时释放进程级 HTTP 连接池
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None
    _client_factory = None


def clear_org_departments_cache() -> None:
    _fail_until.clear()
    _last_good.clear()


def normalize_department_path(raw: str) -> str:
    return " / ".join(part for part in _PATH_SEPARATORS.split(raw.strip()) if part)


def _parse_items(raw_data: Any) -> list[OrgDepartment]:
    raw_items = raw_data.get("items") if isinstance(raw_data, dict) else None
    if not isinstance(raw_items, list):
        return []
    out: list[OrgDepartment] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        path = normalize_department_path(str(item.get("path") or name))
        if not name or not path:
            continue
        parent = item.get("parent_id")
        out.append(
            OrgDepartment(
                id=str(item.get("id") or ""),
                parent_id=str(parent) if parent else None,
                name=name,
                path=path,
                active=str(item.get("status") or "active") == "active",
            )
        )
    return out


def active_department_paths(departments: Sequence[OrgDepartment]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for dept in departments:
        if dept.active and dept.path and dept.path not in seen:
            seen.add(dept.path)
            out.append(dept.path)
    return out


def resolve_org_department(raw: str, departments: Sequence[OrgDepartment]) -> tuple[str, str]:
    """校验并规范化交付部门，返回 (部门完整路径, 错误说明)。空串允许；停用部门不可新选。"""

    text = normalize_department_path(raw)
    if not text:
        return "", ""
    matches = [dept for dept in departments if dept.path == text]
    if not matches and " / " not in text:
        matches = [dept for dept in departments if dept.name == text]
    if not matches:
        return "", f"交付部门「{text}」不在组织架构中，请从组织架构部门里选择"
    if len(matches) > 1:
        return "", f"有多个部门叫「{text}」，请写完整路径，如「{matches[0].path}」"
    if not matches[0].active:
        return "", f"交付部门「{matches[0].path}」已停用，请选择启用中的部门"
    return matches[0].path, ""


async def get_org_departments(settings: IamDepartmentSettings, *, strict: bool = False) -> list[OrgDepartment]:
    """实时拉取组织架构部门。strict=True 用于写入校验（IAM 不可达回 503）；False 用于选项下拉（异常短时熔断回退）。"""

    base_url = (getattr(settings, "iam_base_url", "") or "").strip().rstrip("/")
    secret = (getattr(settings, "iam_service_secret", "") or "").strip()
    if not base_url or not secret:
        if strict:
            raise DependencyUnavailableError("身份服务未配置，暂时无法校验交付部门")
        return []

    now = time.monotonic()
    if not strict and now < _fail_until.get(base_url, 0.0):
        return list(_last_good.get(base_url, ()))

    try:
        resp = await _get_client().get(
            f"{base_url}/internal/v1/departments",
            headers=internal_headers("thinktank-service", secret),
            timeout=settings.iam_authorize_timeout_seconds,
        )
        resp.raise_for_status()
        payload = resp.json()
        parsed = _parse_items(payload.get("data") if isinstance(payload, dict) else None)
        _last_good[base_url] = parsed
        _fail_until.pop(base_url, None)
        return list(parsed)
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.warning("iam_org_departments_failed", error=str(exc))
        _fail_until[base_url] = now + _FAIL_BACKOFF_SECONDS
        if strict:
            raise DependencyUnavailableError("身份服务暂时不可用，暂时无法校验交付部门") from exc
        return list(_last_good.get(base_url, ()))


async def active_org_department_options(settings: IamDepartmentSettings) -> list[str]:
    """下拉选项用的启用中组织架构部门完整路径列表。"""

    return active_department_paths(await get_org_departments(settings, strict=False))
