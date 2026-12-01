from __future__ import annotations

import uuid
from dataclasses import dataclass

from platform_common.filters import FilterValue


@dataclass(frozen=True, slots=True)
class DepartmentScope:
    """部门筛选展开后的结果：选上级部门时已带上全部下级部门。"""

    ids: frozenset[uuid.UUID]
    # 同时要「未分配部门」的人，和部门取「或」。
    include_none: bool = False


@dataclass(frozen=True, slots=True)
class UserFilters:
    """用户列表的筛选条件。列表、计数和导出共用同一份，所见即所导。"""

    username: FilterValue = None
    status: FilterValue = None
    # 角色 id 之外还接受 none，表示「待分配角色」。
    role_id: FilterValue = None
    # 同时匹配用户名、显示名、电话、邮箱。
    keyword: FilterValue = None
    # 部门 id 之外还接受 none，表示「未分配部门」。查询前由 departments.resolve_filters 展开成 department_scope。
    department_id: FilterValue = None
    department_scope: DepartmentScope | None = None
