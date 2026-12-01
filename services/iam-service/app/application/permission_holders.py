"""按模块与能力反查拥有该权限的账号清单，以及防公式注入的 Excel 导出。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from io import BytesIO

from anyio import to_thread
from openpyxl import Workbook
from platform_common.errors import ApiError, ErrorCode, NotFoundError
from platform_common.excel import active_worksheet, append_text_row
from platform_common.request_context import get_request_id
from sqlalchemy.ext.asyncio import AsyncSession

from app.application import departments as department_service
from app.core.config import get_settings
from app.domain.authorization import GRANTABLE_LEVELS, level_bits, level_from_bits, level_satisfies, max_level
from app.domain.enums import GrantLevel, NodeType, UserStatus
from app.domain.models import Resource, Role, User
from app.domain.resource_groups import group_name
from app.domain.thinktank_catalog import (
    THINKTANK_DOWNLOAD_BY_LIBRARY,
    THINKTANK_DOWNLOAD_CODES,
    THINKTANK_FAVORITES_CODE,
    THINKTANK_LIBRARY_CODES,
    THINKTANK_SCOPE_PREFIXES,
)
from app.repositories import outbox as outbox_repo
from app.repositories import resources as resource_repo

_LIBRARY_BY_DOWNLOAD: dict[str, str] = {dl: lib for lib, dl in THINKTANK_DOWNLOAD_BY_LIBRARY.items()}
_LEVEL_TEXT: dict[str, str] = {
    "READ": "仅查看",
    "EXPORT": "查看和导出",
    "MANAGE": "查看和管理",
    "FULL": "全部权限",
}
_STATUS_TEXT: dict[str, str] = {"active": "启用", "disabled": "已停用"}


@dataclass(slots=True)
class _UserAccumulator:
    user: User
    levels: list[str] = field(default_factory=list)
    sources: list[dict[str, object]] = field(default_factory=list)
    # 智库数据范围按所在子库的档位封顶（能力取交集，同 thinktank-service app/common/levels.cap_level）。
    cap: list[str] | None = None

    def effective(self) -> str | None:
        merged = max_level(self.levels)
        if self.cap is None:
            return merged
        return level_from_bits(level_bits(merged) & level_bits(max_level(self.cap)))


def _format_level(resource_code: str, level: str) -> str:
    if resource_code in THINKTANK_DOWNLOAD_CODES:
        return "可下载" if level != "NONE" else "不可下载"
    return _LEVEL_TEXT.get(level, level)


def _source_entry(role: Role | None, level: str) -> dict[str, object]:
    if role is None:
        return {"role_id": None, "role_name": "单独授权", "level": level}
    return {"role_id": str(role.id), "role_name": role.name, "level": level}


def _collect_holders(
    target_id: uuid.UUID,
    rows: list[tuple[uuid.UUID, User, str, Role | None]],
    *,
    library_ids: set[uuid.UUID],
    parent_lib_id: uuid.UUID | None,
    cap_by_library: bool = False,
) -> dict[uuid.UUID, _UserAccumulator]:
    by_user: dict[uuid.UUID, _UserAccumulator] = {}
    lib_users: dict[uuid.UUID, User] = {}
    lib_levels: dict[uuid.UUID, list[str]] = {}
    for res_id, user, level, role in rows:
        if res_id in library_ids:
            lib_levels.setdefault(user.id, []).append(level)
            if level_satisfies(level, GrantLevel.READ):
                lib_users[user.id] = user
        if res_id != target_id:
            continue
        acc = by_user.setdefault(user.id, _UserAccumulator(user=user))
        acc.levels.append(level)
        acc.sources.append(_source_entry(role, level))
    return _apply_library_rules(
        by_user, lib_users, lib_levels, parent_lib_id=parent_lib_id, library_ids=library_ids, cap=cap_by_library
    )


def _apply_library_rules(
    by_user: dict[uuid.UUID, _UserAccumulator],
    lib_users: dict[uuid.UUID, User],
    lib_levels: dict[uuid.UUID, list[str]],
    *,
    parent_lib_id: uuid.UUID | None,
    library_ids: set[uuid.UUID],
    cap: bool,
) -> dict[uuid.UUID, _UserAccumulator]:
    if parent_lib_id is not None:
        # 下载原文件、数据范围都建立在对应子库可见之上；去掉子库已撤回的残留授权。
        by_user = {uid: acc for uid, acc in by_user.items() if uid in lib_users}
        if cap:
            for uid, acc in by_user.items():
                acc.cap = lib_levels.get(uid, [])
    elif library_ids:
        # 拥有任意智库子库查看权限时自动包含「我的收藏」查看权。
        for uid, user in lib_users.items():
            acc = by_user.setdefault(uid, _UserAccumulator(user=user))
            acc.levels.append(GrantLevel.READ)
            if not any(src["role_name"] == "智库子库自动包含" for src in acc.sources):
                acc.sources.append({"role_id": None, "role_name": "智库子库自动包含", "level": GrantLevel.READ})
    return by_user


def _matches_keyword(user: User, department: str, query: str) -> bool:
    if not query:
        return True
    return query in user.username.lower() or query in user.display_name.lower() or query in department.lower()


def _scope_library(resource: Resource, by_id: dict[uuid.UUID, Resource]) -> Resource | None:
    """数据范围资源（thinktank.file_type.* 等）挂在「子库 → 范围目录」下，顺着上级找到所在子库。"""

    if not resource.code.startswith(THINKTANK_SCOPE_PREFIXES):
        return None
    node = by_id.get(resource.parent_id) if resource.parent_id else None
    while node is not None:
        if node.code in THINKTANK_LIBRARY_CODES:
            return node
        node = by_id.get(node.parent_id) if node.parent_id else None
    return None


def _related_libraries(
    resource: Resource, by_code: dict[str, Resource], by_id: dict[uuid.UUID, Resource]
) -> tuple[list[uuid.UUID], set[uuid.UUID], uuid.UUID | None]:
    code = resource.code
    parent_lib_code = _LIBRARY_BY_DOWNLOAD.get(code)
    parent_lib = by_code.get(parent_lib_code) if parent_lib_code else _scope_library(resource, by_id)
    if parent_lib is not None:
        return [parent_lib.id], {parent_lib.id}, parent_lib.id
    if code == THINKTANK_FAVORITES_CODE:
        libs = [
            lib.id
            for lib_code in THINKTANK_LIBRARY_CODES
            if (lib := by_code.get(lib_code)) is not None and lib.published
        ]
        return libs, set(libs), None
    return [], set(), None


async def list_permission_holders(
    session: AsyncSession,
    *,
    resource_code: str,
    required_level: str = "READ",
    include_disabled: bool = False,
    keyword: str | None = None,
) -> dict[str, object]:
    """查询具备某资源指定能力（按位掩码判定，支持角色叠加）的全部账号。"""

    code = resource_code.strip()
    level_key = required_level.strip().upper()
    if level_key not in GRANTABLE_LEVELS:
        raise ApiError("筛选能力档位无效，仅支持 READ / EXPORT / MANAGE / FULL", code=ErrorCode.VALIDATION_ERROR)

    all_resources = await resource_repo.list_all_resources(session)
    by_id: dict[uuid.UUID, Resource] = {item.id: item for item in all_resources}
    by_code: dict[str, Resource] = {item.code: item for item in all_resources}
    resource = by_code.get(code)
    if resource is None or not resource.published or resource.node_type != NodeType.RESOURCE:
        raise NotFoundError("资源不存在或尚未发布")

    extra_ids, library_ids, parent_lib_id = _related_libraries(resource, by_code, by_id)
    rows = await resource_repo.list_resource_grant_sources(session, [resource.id, *extra_ids])
    by_user = _collect_holders(
        resource.id,
        rows,
        library_ids=library_ids,
        parent_lib_id=parent_lib_id,
        cap_by_library=code.startswith(THINKTANK_SCOPE_PREFIXES),
    )

    query = (keyword or "").strip().lower()
    # 部门一次查完；关键词也能按部门找（输入「产品部」列出产品部里有这个权限的人）。
    departments = await department_service.names_for_users(session, [acc.user.id for acc in by_user.values()])
    matched: list[dict[str, object]] = []
    for acc in by_user.values():
        if not include_disabled and acc.user.status != UserStatus.ACTIVE:
            continue
        department = departments.get(str(acc.user.id), "")
        if not _matches_keyword(acc.user, department, query):
            continue
        effective = acc.effective()
        if not level_satisfies(effective, level_key):
            continue
        matched.append(
            {
                "user_id": str(acc.user.id),
                "username": acc.user.username,
                "display_name": acc.user.display_name,
                "department_name": department,
                "status": acc.user.status,
                "effective_level": effective,
                "sources": acc.sources,
            }
        )

    matched.sort(key=lambda item: (item["status"] != UserStatus.ACTIVE, str(item["username"]).lower()))
    return {
        "resource": {
            "code": resource.code,
            "name": resource.name,
            "group_name": group_name(resource.code, resource, by_id),
        },
        "required_level": level_key,
        "total": len(matched),
        "items": matched,
    }


def _build_holders_xlsx(
    resource_label: str,
    resource_code: str,
    required_label: str,
    items: list[dict[str, object]],
) -> bytes:
    wb = Workbook()
    ws = active_worksheet(wb)
    ws.title = "权限人员清单"
    append_text_row(ws, ["用户名", "姓名", "部门", "账号状态", "目标资源", "筛选能力", "实际生效档位", "权限来源"])
    for item in items:
        sources = item.get("sources")
        source_parts: list[str] = []
        if isinstance(sources, list):
            for src in sources:
                if isinstance(src, dict):
                    lvl = _format_level(resource_code, str(src.get("level") or ""))
                    source_parts.append(f"{src.get('role_name', '')}（{lvl}）")
        append_text_row(
            ws,
            [
                str(item.get("username") or ""),
                str(item.get("display_name") or ""),
                str(item.get("department_name") or ""),
                _STATUS_TEXT.get(str(item.get("status") or ""), str(item.get("status") or "")),
                resource_label,
                required_label,
                _format_level(resource_code, str(item.get("effective_level") or "")),
                "、".join(source_parts),
            ],
        )
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def export_permission_holders(
    session: AsyncSession,
    *,
    resource_code: str,
    required_level: str = "READ",
    include_disabled: bool = False,
    keyword: str | None = None,
    actor: User | None = None,
) -> tuple[bytes, str]:
    """导出按权限反查出的人员清单 Excel（逐格按文本写入，防公式注入）。"""

    result = await list_permission_holders(
        session,
        resource_code=resource_code,
        required_level=required_level,
        include_disabled=include_disabled,
        keyword=keyword,
    )
    raw_items = result["items"]
    items = raw_items if isinstance(raw_items, list) else []
    limit = get_settings().export_max_rows
    if len(items) > limit:
        raise ApiError(
            f"导出结果 {len(items)} 行，超过单次上限 {limit} 行，请先缩小筛选范围",
            code=ErrorCode.VALIDATION_ERROR,
            http_status=422,
        )
    raw_res = result["resource"]
    res_info = raw_res if isinstance(raw_res, dict) else {}
    res_name = str(res_info.get("name") or resource_code)
    res_group = str(res_info.get("group_name") or "")
    resource_label = f"{res_group} / {res_name}" if res_group else res_name
    required_label = _format_level(resource_code, str(result["required_level"]))
    payload = await to_thread.run_sync(_build_holders_xlsx, resource_label, resource_code, required_label, items)
    if actor is not None:
        await outbox_repo.enqueue(
            session,
            event_type="iam.permissions.holders_exported",
            payload={
                "actor_id": str(actor.id),
                "actor_name": actor.display_name,
                "target_id": resource_code,
                "resource_code": resource_code,
                "required_level": result["required_level"],
                "count": len(items),
                "request_id": get_request_id(),
                "outcome": "success",
            },
        )
    safe_name = res_name.replace("/", "_").replace("\\", "_")
    return payload, f"权限人员清单_{safe_name}.xlsx"
