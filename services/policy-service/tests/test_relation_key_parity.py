"""解读行的关联主键有两处算法：AI 写入（interpret_rules.relation_key），
人工新建、编辑、导入（region.make_relation_key）。

两边一旦算得不一样，人打开一条 AI 行原样保存，关联主键就变了：这行被算成「人工改过」，之后重新解读、补市场机会都跳过它，
还可能和同政策的另一行撞唯一约束。这里用同一份输入核对两边结果一致。
"""

from __future__ import annotations

import pytest

from app.aitag.domain import interpret_rules
from app.policy.application.region import make_relation_key
from app.policy.domain.fields import SCENARIO_NAME_FIELDS

CONTENT_ID = "8f14e45fceea167a5a36dedd4bea2543" * 3  # 比 UID_MAX 长：AI 行的政策 uid 按它截


def _values(code: str, opportunity: str, names: tuple[str, ...]) -> dict[str, str]:
    return {
        "industry_scenario_code": code,
        "opportunity_type": opportunity,
        **dict(zip(interpret_rules.LEVEL_FIELDS, names, strict=True)),
    }


CASES = [
    pytest.param("A01B02", "新建", ("政务", "数字政府", "政务服务", "一网通办", "", ""), id="已有场景带编码"),
    pytest.param("", "扩容", ("交通", "智慧交通", "城市交通", "信号控制", "绿波协调", ""), id="新增场景用名称"),
    pytest.param("", "", ("医卫", "", "", "互联网医院", "", ""), id="只有一二级名称"),
    pytest.param("", "新建", ("", "", "", "", "", ""), id="六级名称全空"),
]


def test_name_fields_are_listed_in_the_same_order() -> None:
    assert tuple(SCENARIO_NAME_FIELDS) == interpret_rules.LEVEL_FIELDS


@pytest.mark.parametrize(("code", "opportunity", "names"), CASES)
def test_ai_and_manual_relation_keys_agree(code: str, opportunity: str, names: tuple[str, ...]) -> None:
    values = _values(code, opportunity, names)
    policy_uid = CONTENT_ID[: interpret_rules.UID_MAX]  # AI 行写入时的 policy_uid（interpreting._new_row）

    ai_key = interpret_rules.relation_key(CONTENT_ID, values)
    manual_key = make_relation_key(policy_uid, code, opportunity, [values[field] for field in SCENARIO_NAME_FIELDS])

    assert ai_key == manual_key
