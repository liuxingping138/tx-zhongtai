"""部门树的纯计算：找下级、判成环、拼路径。只依赖 (id, parent_id) 对，便于单测。"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

# 部门筛选里的特殊值：没有分配部门的账号。和真实部门一起选时取「或」。
NO_DEPARTMENT = "none"
# 树再深就没法在页面上看了，也防止数据错乱时无限往上找。
MAX_DEPTH = 6

ParentMap = Mapping[uuid.UUID, uuid.UUID | None]


def parent_map(rows: Iterable[tuple[uuid.UUID, uuid.UUID | None]]) -> dict[uuid.UUID, uuid.UUID | None]:
    return dict(rows)


def ancestors(parents: ParentMap, department_id: uuid.UUID) -> list[uuid.UUID]:
    """从直接上级到顶层；遇到环（脏数据）就停。"""

    out: list[uuid.UUID] = []
    seen = {department_id}
    current = parents.get(department_id)
    while current is not None and current not in seen:
        out.append(current)
        seen.add(current)
        current = parents.get(current)
    return out


def descendants(parents: ParentMap, roots: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    """这些部门自己以及所有下级部门。"""

    children: dict[uuid.UUID, list[uuid.UUID]] = {}
    for child, parent in parents.items():
        if parent is not None:
            children.setdefault(parent, []).append(child)
    out: set[uuid.UUID] = set()
    stack = [root for root in roots if root in parents]
    while stack:
        current = stack.pop()
        if current in out:
            continue
        out.add(current)
        stack.extend(children.get(current, []))
    return out


def depth(parents: ParentMap, department_id: uuid.UUID) -> int:
    """顶层部门为 1。"""

    return len(ancestors(parents, department_id)) + 1


def subtree_height(parents: ParentMap, department_id: uuid.UUID) -> int:
    """以它为根的子树有几层（只有自己为 1）。"""

    below = descendants(parents, [department_id])
    return max(len(ancestors(parents, item)) for item in below) - len(ancestors(parents, department_id)) + 1


def would_cycle(parents: ParentMap, department_id: uuid.UUID, new_parent: uuid.UUID | None) -> bool:
    """把它挪到 new_parent 下面会不会成环：新上级不能是它自己或它的下级。"""

    if new_parent is None:
        return False
    return new_parent in descendants(parents, [department_id])


# 导入时完整路径的分隔写法：「研究中心 / 行业研究部」「研究中心/行业研究部」「研究中心>行业研究部」都认。
_PATH_SEPARATORS = re.compile(r"\s*[/／>＞]\s*")


@dataclass(frozen=True, slots=True)
class DepartmentRef:
    id: uuid.UUID
    path: str
    name: str
    active: bool


def normalize_path(raw: str) -> str:
    return " / ".join(part for part in _PATH_SEPARATORS.split(raw.strip()) if part)


def has_path_separator(raw: str) -> bool:
    return bool(_PATH_SEPARATORS.search(raw))


def resolve_import_value(raw: str, departments: Iterable[DepartmentRef]) -> tuple[uuid.UUID | None, str]:
    """Excel「部门」一格对到哪个部门：先按完整路径，再按名称（名称要唯一）。返回 (部门 id, 错误说明)。

    空格表示不分配部门；停用的部门不能放人；同名部门不止一个时要写完整路径。
    """

    text = normalize_path(raw)
    if not text:
        return None, ""
    refs = list(departments)
    matches = [ref for ref in refs if ref.path == text]
    if not matches and " / " not in text:
        matches = [ref for ref in refs if ref.name == text]
    if not matches:
        return None, f"没有叫「{text}」的部门，先在部门管理里建好"
    if len(matches) > 1:
        example = matches[0].path
        return None, f"有多个部门叫「{text}」，请写完整路径，如「{example}」"
    if not matches[0].active:
        return None, f"「{matches[0].path}」已停用，不能再把人放进去"
    return matches[0].id, ""


def path_names(parents: ParentMap, names: Mapping[uuid.UUID, str], department_id: uuid.UUID) -> str:
    """「研究中心 / 行业研究部」这样的完整路径，用于下拉和导出。"""

    chain = [department_id, *ancestors(parents, department_id)]
    return " / ".join(names.get(item, "") for item in reversed(chain))
