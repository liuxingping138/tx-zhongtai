"""IAM 公共表 ORM 模型。不包含任何业务表。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from platform_common.orm_base import Base
from platform_common.scheduler.models import (
    ScheduledJobMixin,
    ScheduledRunMixin,
    SchedulerHeartbeatMixin,
    run_table_args,
)
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class User(Base):
    __tablename__ = "iam_users"
    # 已删除账号不占用户名，同名可以再建。和若依按 del_flag 校验用户名一样。
    __table_args__ = (
        Index(
            "uq_iam_users_username_live",
            "username",
            unique=True,
            postgresql_where=text("status <> 'deleted'"),
            sqlite_where=text("status <> 'deleted'"),
        ),
        {"comment": "用户"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    username: Mapped[str] = mapped_column(String(64), nullable=False, comment="用户名")
    display_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="显示名")
    # 联系方式只做记录和展示，不用于登录或找回密码，所以不要求唯一。
    phone: Mapped[str] = mapped_column(String(32), nullable=False, default="", server_default="", comment="电话")
    email: Mapped[str] = mapped_column(String(254), nullable=False, default="", server_default="", comment="邮箱")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False, comment="密码哈希")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", comment="状态")
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="必须改密")
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="最近改密时间"
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="最近登录时间"
    )
    last_login_ip: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default="", comment="最近登录IP"
    )
    # 人在哪个部门，只做组织归属和筛选，不参与权限判定（权限仍只看角色和单独授权）。
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("iam_departments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="所属部门ID",
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="版本号")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="创建时间")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="更新时间")

    user_roles: Mapped[list[UserRole]] = relationship(back_populates="user")


class Department(Base):
    """公司组织架构：部门树。上级为空的是顶层部门；同一上级下名称不重复。"""

    __tablename__ = "iam_departments"
    __table_args__ = (
        Index(
            "uq_iam_departments_top_name",
            "name",
            unique=True,
            postgresql_where=text("parent_id IS NULL"),
            sqlite_where=text("parent_id IS NULL"),
        ),
        Index(
            "uq_iam_departments_parent_name",
            "parent_id",
            "name",
            unique=True,
            postgresql_where=text("parent_id IS NOT NULL"),
            sqlite_where=text("parent_id IS NOT NULL"),
        ),
        {"comment": "部门"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("iam_departments.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
        comment="上级部门ID",
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="部门名称")
    # 负责人可以不在这个部门里（上级部门的人兼管下级很常见）；账号删除时清空。
    # 部门、用户两张表互相引用，这个外键在建表之后再加（use_alter），否则建表顺序成环。
    leader_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("iam_users.id", ondelete="SET NULL", use_alter=True, name="iam_departments_leader_id_fkey"),
        nullable=True,
        index=True,
        comment="负责人ID",
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="排序")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", server_default="active", comment="状态"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="版本号")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="创建时间")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="更新时间")


class Role(Base):
    __tablename__ = "iam_roles"
    __table_args__ = {"comment": "角色"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, comment="角色编码")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="角色名称")
    # 写给管理员看的职责说明，例如「负责政策三张表的日常维护」，分配角色时据此判断选哪个。
    description: Mapped[str] = mapped_column(
        String(500), nullable=False, default="", server_default="", comment="角色说明"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", comment="状态")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否内置")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="版本号")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="创建时间")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="更新时间")


class UserRole(Base):
    __tablename__ = "iam_user_roles"
    # 唯一性由 (user_id, role_id) 复合主键保证，库里就是这一个约束
    # （名字沿用 uq_iam_user_roles_user_role）。不要再额外声明同列的
    # UniqueConstraint，那会让 alembic check 反复提议补一个不存在的约束。
    __table_args__ = {"comment": "用户角色关系"}

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_users.id", ondelete="RESTRICT"), primary_key=True, comment="用户ID"
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_roles.id", ondelete="RESTRICT"), primary_key=True, comment="角色ID"
    )
    granted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, comment="授权人ID")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="授权时间")

    user: Mapped[User] = relationship(back_populates="user_roles")


class Resource(Base):
    __tablename__ = "iam_resources"
    __table_args__ = {"comment": "资源"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, comment="资源编码")
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_resources.id", ondelete="RESTRICT"), nullable=True, comment="父资源ID"
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="资源名称")
    service_code: Mapped[str] = mapped_column(String(64), nullable=False, comment="所属服务")
    node_type: Mapped[str] = mapped_column(String(16), nullable=False, comment="节点类型")
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否发布")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="排序")


class ResourceAction(Base):
    __tablename__ = "iam_resource_actions"
    __table_args__ = (
        UniqueConstraint("resource_id", "action_code", name="uq_iam_resource_actions_resource_action"),
        {"comment": "资源动作"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_resources.id", ondelete="RESTRICT"), nullable=False, comment="资源ID"
    )
    action_code: Mapped[str] = mapped_column(String(64), nullable=False, comment="动作编码")
    required_level: Mapped[str] = mapped_column(String(8), nullable=False, comment="所需权限级别")


class RoleGrant(Base):
    __tablename__ = "iam_role_grants"
    # 同 UserRole：唯一性由 (role_id, resource_id) 复合主键保证。
    __table_args__ = {"comment": "角色授权"}

    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_roles.id", ondelete="RESTRICT"), primary_key=True, comment="角色ID"
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_resources.id", ondelete="RESTRICT"), primary_key=True, comment="资源ID"
    )
    level: Mapped[str] = mapped_column(String(8), nullable=False, comment="授权级别")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, comment="更新人ID")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="更新时间")


class UserGrant(Base):
    """角色之外单独给某个人的授权。实际权限 = 他所有启用角色和这里，按模块取最高一档。"""

    __tablename__ = "iam_user_grants"
    __table_args__ = {"comment": "用户单独授权"}

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_users.id", ondelete="RESTRICT"), primary_key=True, comment="用户ID"
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_resources.id", ondelete="RESTRICT"), primary_key=True, comment="资源ID"
    )
    level: Mapped[str] = mapped_column(String(8), nullable=False, comment="授权级别")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, comment="更新人ID")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="更新时间")


class IpWhitelistEntry(Base):
    """限定公司网络的模块（智库），这个人从这个 IP 来、没到期就放行。到期不删，留着看历史、可续期。"""

    __tablename__ = "iam_ip_whitelist"
    __table_args__ = (
        Index("ix_iam_ip_whitelist_user_expires", "user_id", "expires_at"),
        {"comment": "访问白名单"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_users.id", ondelete="CASCADE"), nullable=False, comment="用户ID"
    )
    ip_range: Mapped[str] = mapped_column(String(64), nullable=False, comment="IP或网段")
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="", comment="开通原因")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="到期时间")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, comment="开通人ID")
    created_by_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="开通人")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="开通时间")
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, comment="最后修改人ID")
    updated_by_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="最后修改人")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="最后修改时间")


class MenuItem(Base):
    __tablename__ = "iam_menu_items"
    __table_args__ = {"comment": "菜单项"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_menu_items.id", ondelete="RESTRICT"), nullable=True, comment="父菜单ID"
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="菜单标题")
    route_name: Mapped[str | None] = mapped_column(String(128), nullable=True, comment="路由名称")
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("iam_resources.id", ondelete="RESTRICT"), nullable=True, comment="关联资源ID"
    )
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="图标")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="排序")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")


class Session(Base):
    __tablename__ = "iam_sessions"
    __table_args__ = {"comment": "登录会话"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("iam_users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="用户ID",
    )
    family_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True, comment="会话族ID")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="创建时间")
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, comment="过期时间"
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, comment="撤销时间")
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="最近活跃时间")
    client_info: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True, comment="客户端信息")


class RefreshToken(Base):
    __tablename__ = "iam_refresh_tokens"
    __table_args__ = {"comment": "刷新令牌"}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="主键")
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("iam_sessions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="会话ID",
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, comment="令牌哈希")
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="签发时间")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="过期时间")
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, comment="消费时间")
    replaced_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, comment="替换令牌ID")


class OutboxEvent(Base):
    __tablename__ = "iam_outbox"
    __table_args__ = {"comment": "身份服务出站事件"}

    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid, comment="事件ID")
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, comment="事件类型")
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="事件结构版本")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, comment="事件内容")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True, comment="投递状态")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="重试次数")
    next_retry_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True, comment="下次重试时间"
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, comment="租约截止时间")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="创建时间")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="失败原因")


class ScheduledJob(ScheduledJobMixin, Base):
    __tablename__ = "iam_scheduled_jobs"
    __table_args__ = {"comment": "定时任务配置"}


class ScheduledRun(ScheduledRunMixin, Base):
    __tablename__ = "iam_scheduled_runs"
    __jobs_table__ = "iam_scheduled_jobs"
    __table_args__ = run_table_args("定时任务执行记录")


class SchedulerHeartbeat(SchedulerHeartbeatMixin, Base):
    __tablename__ = "iam_scheduler_heartbeat"
    __table_args__ = {"comment": "调度进程心跳"}
