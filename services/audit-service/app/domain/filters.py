from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from platform_common.filters import FilterValue

# 部门筛选里的特殊值：没有分配部门的人（和身份服务的 NO_DEPARTMENT 一致）。
NO_DEPARTMENT = "none"


@dataclass(frozen=True, slots=True)
class EventFilters:
    """操作日志的筛选条件。计数和分页查询共用同一份，保证总数与列表口径一致。"""

    occurred_from: datetime | None = None
    occurred_to: datetime | None = None
    actor_id: str | None = None
    actor_name: FilterValue = None
    # 业务模块：模块编码的第一段（auth、system、policy……），等于这一段或以「这一段.」打头都算。
    module_root: FilterValue = None
    module_code: FilterValue = None
    business_line: FilterValue = None
    action_code: FilterValue = None
    outcome: FilterValue = None
    # 操作人所在部门：部门 id（选上级连下级），none 表示没分配部门的人。审计库里没有部门，
    # 查询前由 application.query 经身份服务换成 actor_ids（这些部门里的账号 id）。
    actor_department: FilterValue = None
    actor_ids: tuple[str, ...] | None = None
