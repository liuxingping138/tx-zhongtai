"""用户详情「最终生效权限」里每个模块归到哪一组。不访问数据库，便于单测。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Protocol

from app.domain.enums import NodeType
from app.domain.thinktank_catalog import THINKTANK_DOWNLOAD_CODES


class ResourceLike(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def parent_id(self) -> uuid.UUID | None: ...
    @property
    def node_type(self) -> str: ...


def group_name(code: str, resource: ResourceLike | None, by_id: Mapping[uuid.UUID, ResourceLike]) -> str:
    """一般是上级目录名；目录下再分子目录的（码表管理 → 数据字典 / 智库码表）写成「父目录 · 子目录」。

    智库子库的「下载原文件」挂在子库下，按子库所在的目录（智库）归组，和菜单权限页一致。
    """

    parent = by_id.get(resource.parent_id) if resource and resource.parent_id else None
    if parent is None:
        return ""
    grand = by_id.get(parent.parent_id) if parent.parent_id else None
    if code in THINKTANK_DOWNLOAD_CODES:
        return (grand or parent).name
    if grand is not None and parent.node_type == NodeType.DIRECTORY and grand.node_type == NodeType.DIRECTORY:
        return f"{grand.name} · {parent.name}"
    return parent.name
