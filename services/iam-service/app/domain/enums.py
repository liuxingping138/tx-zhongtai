"""IAM 领域枚举。"""

from __future__ import annotations

from enum import StrEnum


class UserStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"
    # 逻辑删除：行还在，用来对上操作日志；列表、登录和成员里都不再出现。
    DELETED = "deleted"


class RoleStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class NodeType(StrEnum):
    DIRECTORY = "directory"
    RESOURCE = "resource"


class GrantLevel(StrEnum):
    """授权档位。按能力位算（见 domain/authorization.LEVEL_BITS）：查看 1、导出 2、管理 4，导出和管理互不包含。

    MANAGE 是后加的「查看 + 管理、不能导出」；库里原有的 FULL 仍是查看 + 导出 + 管理，存量授权不变。
    """

    READ = "READ"
    # 导出单列：能看不等于能把整表数据带走。
    EXPORT = "EXPORT"
    MANAGE = "MANAGE"
    FULL = "FULL"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    FAILED = "failed"
    DEAD = "dead"


class SecurityClass(StrEnum):
    """路由安全分类。每个外部/内部路由必须显式声明，供覆盖测试发现遗漏。"""

    PUBLIC_AUTH = "public_auth"
    RESTRICTED_SESSION = "restricted_session"
    AUTHENTICATED = "authenticated"
    RESOURCE_AUTHORIZED = "resource_authorized"
    INTERNAL = "internal"
    HEALTH = "health"
