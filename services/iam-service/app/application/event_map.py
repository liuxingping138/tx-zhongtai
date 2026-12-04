"""把 IAM Outbox 映射为审计写入体。不信任、不透传 source_service。"""

from __future__ import annotations

from typing import Any

from app.application.redact import redact
from app.domain.models import OutboxEvent

_EVENT_META: dict[str, tuple[str, str, str, str]] = {
    "auth.login.succeeded": ("auth", "login", "user", "登录成功"),
    "auth.login.failed": ("auth", "login", "user", "登录失败"),
    "auth.password.change_failed": ("auth", "password_change", "user", "修改密码失败（原密码不正确）"),
    "auth.refresh.replayed": ("auth", "refresh", "session", "刷新令牌重放"),
    "auth.logout": ("auth", "logout", "session", "退出登录"),
    "auth.logout_all": ("auth", "logout_all", "user", "退出全部会话"),
    "auth.password.changed": ("auth", "password_change", "user", "修改密码"),
    "iam.user.created": ("system.users", "create", "user", "创建用户"),
    "iam.user.updated": ("system.users", "update", "user", "更新用户"),
    "iam.user.deleted": ("system.users", "delete", "user", "删除用户"),
    "iam.user.exported": ("system.users", "export", "user", "导出用户"),
    "iam.user.password_reset": ("system.users", "reset_password", "user", "重置密码"),
    "iam.user.sessions_revoked": ("system.users", "revoke_sessions", "user", "强制下线"),
    "iam.session.revoked": ("system.users", "revoke_session", "user", "下线一台设备"),
    "iam.user.unlocked": ("system.users", "unlock", "user", "解除登录锁定"),
    "iam.login_ip.unlocked": ("system.users", "unlock_ip", "ip", "解除出口 IP 登录限制"),
    "iam.department.created": ("system.departments", "create", "department", "新建部门"),
    "iam.department.updated": ("system.departments", "update", "department", "修改部门"),
    "iam.department.deleted": ("system.departments", "delete", "department", "删除部门"),
    "iam.ip_whitelist.created": ("system.ip_whitelist", "create", "ip_whitelist", "开通访问白名单"),
    "iam.ip_whitelist.updated": ("system.ip_whitelist", "update", "ip_whitelist", "修改访问白名单"),
    "iam.ip_whitelist.deleted": ("system.ip_whitelist", "delete", "ip_whitelist", "删除访问白名单"),
    "iam.user.grants_replaced": ("system.permissions", "grant", "user", "单独授权"),
    "iam.user.roles_replaced": ("system.users", "assign_roles", "user", "分配用户角色"),
    "iam.user.protect_denied": ("system.users", "protect", "user", "拒绝管理受保护用户"),
    "iam.superadmin.protect": ("system.users", "protect", "user", "保护最后超级管理员"),
    "iam.role.created": ("system.roles", "create", "role", "创建角色"),
    "iam.role.updated": ("system.roles", "update", "role", "更新角色"),
    "iam.role.protect_denied": ("system.roles", "protect", "role", "拒绝管理受保护角色"),
    "iam.role.grants_replaced": ("system.permissions", "grant", "role", "替换角色授权"),
    "iam.role.grant_denied": ("system.permissions", "grant", "role", "拒绝角色授权"),
    "iam.permissions.holders_exported": ("system.permissions", "read", "resource", "导出权限人员清单"),
    "iam.catalog.synced": ("system", "catalog_sync", "catalog", "同步资源清单"),
    "iam.admin.created": ("system.users", "admin_create", "user", "创建初始管理员"),
    "iam.authz.denied": ("system", "authorize", "resource", "鉴权拒绝"),
    "scheduler.updated": ("system.scheduler", "update", "scheduled_job", "修改每日计划"),
    "scheduler.triggered": ("system.scheduler", "execute", "scheduled_job", "手动执行定时任务"),
}


def _target_id(payload: dict[str, Any], target_type: str) -> str | None:
    for key in ("target_id", "role_id", "session_id", "user_id"):
        value = payload.get(key)
        if value:
            return str(value)
    if target_type == "user" and payload.get("username"):
        return str(payload["username"])
    return None


def _actor_name(event_type: str, payload: dict[str, Any]) -> str | None:
    # 只有登录、改密这类 auth.* 事件里的 username 是操作人自己；管理类事件（建人、删人、分配角色、
    # 白名单）的 username 是被操作的人，拿它当操作人会让操作日志「人员」列记成对方。
    keys = ("actor_name", "username") if event_type.startswith("auth.") else ("actor_name",)
    for key in keys:
        value = payload.get(key)
        if value:
            return str(value)[:128]
    return None


def map_outbox_to_ingest(event: OutboxEvent) -> dict[str, Any]:
    payload = event.payload if isinstance(event.payload, dict) else {}
    safe = redact(payload)
    module_code, action_code, target_type, label = _EVENT_META.get(
        event.event_type, ("iam", event.event_type, "event", event.event_type)
    )
    outcome = str(safe.get("outcome") or "success")
    actor = _actor_name(event.event_type, safe)
    if event.event_type == "auth.login.failed" and not safe.get("actor_id"):
        # 对不上账号的失败（乱填的用户名）不当操作人：操作日志的「操作人」筛选项是逐个不同值跳的，
        # 塞满垃圾用户名既慢又没法用。输入的用户名还在目标和摘要里，登录日志照样看得到。
        actor = None
    target = _target_id(safe, target_type)
    summary_bits = [label]
    if actor:
        summary_bits.append(actor)
    if target:
        summary_bits.append(str(target))
    return {
        "event_id": str(event.event_id),
        "occurred_at": event.created_at.isoformat(),
        "schema_version": event.schema_version,
        "request_id": safe.get("request_id"),
        "actor_id": safe.get("actor_id"),
        "actor_name_snapshot": actor,
        "module_code": module_code,
        "action_code": action_code,
        "target_type": target_type,
        "target_id": target,
        "outcome": outcome,
        "error_code": safe.get("reason") or safe.get("error_code"),
        "client_ip": safe.get("client_ip"),
        "user_agent": safe.get("user_agent"),
        "changes": safe,
        "summary": " / ".join(str(item) for item in summary_bits if item),
    }
