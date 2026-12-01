from __future__ import annotations

import uuid
from types import SimpleNamespace

from app.domain.resource_groups import group_name


def _node(name: str, node_type: str, parent: SimpleNamespace | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), name=name, node_type=node_type, parent_id=parent.id if parent else None)


def test_group_name_joins_directory_and_sub_directory() -> None:
    codebook = _node("码表管理", "directory")
    dictionary = _node("数据字典", "directory", codebook)
    thinktank_dicts = _node("智库码表", "directory", codebook)
    area = _node("省市区码表", "resource", dictionary)
    industries = _node("行业类别码表", "resource", thinktank_dicts)
    by_id = {item.id: item for item in (codebook, dictionary, thinktank_dicts, area, industries)}

    assert group_name("codebook.area_codes", area, by_id) == "码表管理 · 数据字典"
    assert group_name("codebook.thinktank_industries", industries, by_id) == "码表管理 · 智库码表"


def test_group_name_keeps_single_directory_and_thinktank_special_cases() -> None:
    policy = _node("政策", "directory")
    sources = _node("信源管理", "resource", policy)
    thinktank = _node("智库", "directory")
    knowledge = _node("资料库", "resource", thinktank)
    download = _node("资料库下载", "resource", knowledge)
    file_type_dir = _node("文件类型范围", "directory", knowledge)
    product = _node("文件类型：产品", "resource", file_type_dir)
    by_id = {item.id: item for item in (policy, sources, thinktank, knowledge, download, file_type_dir, product)}

    assert group_name("policy.sources", sources, by_id) == "政策"
    # 下载原文件按子库所在的目录归组
    assert group_name("thinktank.knowledge.download", download, by_id) == "智库"
    # 范围目录挂在资源（子库）下，不是「目录 · 目录」，只写范围目录名
    assert group_name("thinktank.file_type.product", product, by_id) == "文件类型范围"
    assert group_name("unknown", None, by_id) == ""
