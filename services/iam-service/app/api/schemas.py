from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class PasswordChangeRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class TokenPayload(BaseModel):
    access_token: str
    token_type: str = "Bearer"  # noqa: S105  OAuth 令牌类型名，不是口令
    expires_in: int
    must_change_password: bool


class MePayload(BaseModel):
    id: str
    username: str
    display_name: str
    must_change_password: bool
    status: str
    is_superadmin: bool
    roles: list[str] = []


class CsrfPayload(BaseModel):
    csrf_token: str


class UserCreateRequest(StrictModel):
    username: str = Field(min_length=3, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    phone: str = Field(default="", max_length=32)
    email: str = Field(default="", max_length=254)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    # 建账号时一并分配的角色；非空时要求操作人有「权限分配」可管理。
    role_ids: list[uuid.UUID] = Field(default_factory=list)
    department_id: uuid.UUID | None = None


class UserUpdateRequest(StrictModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    # 不传表示不改；传空串表示清空。
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=254)
    status: Literal["active", "disabled"] | None = None
    # 不传表示不改；传 null 表示移出部门（未分配）。
    department_id: uuid.UUID | None = None
    version: int = Field(ge=1)


class UserRolesReplaceRequest(StrictModel):
    role_ids: list[uuid.UUID]
    version: int = Field(ge=1)


class RoleCreateRequest(StrictModel):
    # 不填由系统生成，管理员只需要起中文名。
    code: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)


class RoleCopyRequest(StrictModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)


class RoleMembersAddRequest(StrictModel):
    user_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class RoleUpdateRequest(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    status: Literal["active", "disabled"] | None = None
    version: int = Field(ge=1)


class GrantItem(StrictModel):
    resource_code: str = Field(min_length=1, max_length=128)
    level: Literal["NONE", "READ", "EXPORT", "MANAGE", "FULL"]


class RoleGrantsReplaceRequest(StrictModel):
    version: int = Field(ge=1)
    grants: list[GrantItem]


class UserGrantsReplaceRequest(StrictModel):
    grants: list[GrantItem]
    # 打开单独授权时看到的用户版本号：两个人同时改同一个人，后保存的不能悄悄盖掉先保存的。
    version: int | None = None


class UnlockIpRequest(StrictModel):
    ip: str = Field(min_length=1, max_length=64)


class AuthorizeRequest(StrictModel):
    access_token: str = Field(min_length=1)
    resource: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=64)
    scope_prefixes: list[str] = Field(default_factory=list, max_length=16)
    # 终端用户的来源 IP：限定公司网络的模块（智库）据此核对公司网络和访问白名单，业务服务开了 send_client_ip 才带
    client_ip: str | None = Field(default=None, max_length=64)


class UserDepartmentsRequest(StrictModel):
    # 操作日志一页最多 100 行，操作人去重后不会更多；字符串照收，非法的跳过（登录失败等事件没有真实用户 id）。
    user_ids: list[str] = Field(max_length=200)


class DepartmentMembersRequest(StrictModel):
    # 操作日志的部门筛选：页面多选的部门 id（选上级连下级），include_none 表示连没分配部门的人一起要。
    department_ids: list[str] = Field(default_factory=list, max_length=200)
    include_none: bool = False


class AuthenticateRequest(StrictModel):
    access_token: str = Field(min_length=1)
