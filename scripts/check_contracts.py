"""前后端、服务之间各写一份、必须一起改的常量和清单（原来只靠注释「和 xx 一致」维持）。

每一项在两边各读出值比对，不 import 服务代码（各服务的依赖装在各自的虚拟环境里）：
Python 用 ast 读模块级常量，TypeScript 用正则读 `const 名 = 值`。改了一边忘了另一边，`make check` 就会拦下。
新加这类约定时在 CHECKS 里登记一项，别再只写注释。
"""

from __future__ import annotations

import ast
import operator
import re
import sys
from collections.abc import Callable
from typing import Any

from scan_scope import ROOT

IAM_AUTHZ = "services/iam-service/app/domain/authorization.py"
FE_LEVELS = "frontend/src/permissions/levels.ts"
POLICY_INTERPRETING = "services/policy-service/app/aitag/application/interpreting.py"
FE_AI_TAGGING = "frontend/src/modules/system/scheduler/aiTagging.ts"
AI_RUN_COMPARE = "services/ai-service/app/application/run_compare.py"
FE_SAMPLE_VIEW = "frontend/src/modules/ai/prompts/sampleView.ts"
POLICY_SAMPLES = "services/policy-service/app/aitag/application/samples.py"
AI_BATCH_START = "services/ai-service/app/application/batch_start.py"
POLICY_PIPELINE = "services/policy-service/app/aitag/application/pipeline.py"
AI_MAIN = "services/ai-service/app/main.py"
IAM_THINKTANK = "services/iam-service/app/domain/thinktank_catalog.py"
THINKTANK_SCOPES = "services/thinktank-service/app/knowledge/domain/scopes.py"
THINKTANK_CODEBOOK = "services/thinktank-service/app/common/codebook_client.py"
CODEBOOK_THINKTANK = "services/codebook-service/app/domain/thinktank_dicts.py"
POLICY_PROVINCES = "services/policy-service/app/crawler/domain/provinces.py"
POLICY_RULES = "services/policy-service/app/aitag/domain/rules.py"
POLICY_CONTRACT = "services/policy-service/app/aitag/domain/contract.py"
FE_TASK_FIT = "frontend/src/modules/ai/prompts/taskFit.ts"

_BINOPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
}


class ContractReadError(Exception):
    """约定的某一边读不出来：文件挪了、常量改名了。按失败报，别当成一致。"""


def _read(rel: str) -> str:
    path = ROOT / rel
    if not path.is_file():
        raise ContractReadError(f"{rel} 不存在")
    return path.read_text(encoding="utf-8")


def _eval(node: ast.expr, env: dict[str, Any]) -> Any:
    """常量、元组、列表、字典、加减乘、引用同模块（或 env 里给的）常量。别的写法读不出来就报错。"""

    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Tuple | ast.List):
        return tuple(_eval(item, env) for item in node.elts)
    if isinstance(node, ast.Dict):
        return {_eval(key, env): _eval(value, env) for key, value in zip(node.keys, node.values, strict=True) if key}
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        return _BINOPS[type(node.op)](_eval(node.left, env), _eval(node.right, env))
    if isinstance(node, ast.Name) and node.id in env:
        return env[node.id]
    raise ContractReadError(f"读不出的写法：{ast.unparse(node)}")


def py_constants(rel: str, seed: dict[str, Any] | None = None) -> dict[str, Any]:
    """模块级常量（含 `A, B = 1, 2` 和带注解的写法）。读不出值的赋值跳过，用到时再报。"""

    env: dict[str, Any] = dict(seed or {})
    for stmt in ast.parse(_read(rel)).body:
        targets: list[ast.expr]
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            targets, value = [stmt.target], stmt.value
        else:
            continue
        for target in targets:
            try:
                if isinstance(target, ast.Name):
                    env[target.id] = _eval(value, env)
                elif isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
                    for name, item in zip(target.elts, value.elts, strict=True):
                        if isinstance(name, ast.Name):
                            env[name.id] = _eval(item, env)
            except ContractReadError:
                continue
    return env


def py_value(rel: str, name: str, seed: dict[str, Any] | None = None) -> Any:
    env = py_constants(rel, seed)
    if name not in env:
        raise ContractReadError(f"{rel} 里读不到模块级常量 {name}")
    return env[name]


def py_tuple_after(rel: str, anchor: str) -> tuple[Any, ...]:
    """anchor（正则）之后的第一个括号字面量，给写在调用参数、字典值里的清单用。"""

    text = _read(rel)
    found = re.search(anchor, text, re.S | re.M)
    if found is None:
        raise ContractReadError(f"{rel} 里找不到 {anchor}")
    start = found.end()
    while start < len(text) and text[start] not in "([":
        start += 1
    depth = 0
    for end in range(start, len(text)):
        depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(text[end], 0)
        if depth == 0:
            value = _eval(ast.parse(text[start : end + 1], mode="eval").body, {})
            return tuple(value)
    raise ContractReadError(f"{rel} 里 {anchor} 后面的括号没闭合")


def ts_number(rel: str, name: str) -> int:
    found = re.search(rf"^(?:export\s+)?const\s+{name}\s*(?::[^=]+)?=\s*([0-9_]+)\s*$", _read(rel), re.M)
    if found is None:
        raise ContractReadError(f"{rel} 里读不到数字常量 {name}")
    return int(found.group(1).replace("_", ""))


def ts_string_lists(rel: str, name: str) -> dict[str, tuple[str, ...]]:
    """`const 名: Record<string, string[]> = { 键: ['a', 'b'], ... }`。"""

    found = re.search(rf"const\s+{name}\b[^=]*=\s*\{{(.*?)\n\}}", _read(rel), re.S)
    if found is None:
        raise ContractReadError(f"{rel} 里读不到 {name}")
    entries = re.findall(r"['\"]?([^\s'\":,]+)['\"]?\s*:\s*\[([^\]]*)\]", found.group(1))
    return {key: _quoted(body) for key, body in entries}


def _quoted(body: str) -> tuple[str, ...]:
    return tuple(a or b for a, b in re.findall(r"'([^']*)'|\"([^\"]*)\"", body))


def _same(label: str, left: tuple[str, Any], right: tuple[str, Any]) -> list[str]:
    if left[1] == right[1]:
        return []
    return [f"{label}：{left[0]} 是 {left[1]!r}，{right[0]} 是 {right[1]!r}"]


# ---- 各项约定 ----


def check_level_bits() -> list[str]:
    """授权档位按能力位算，前后端同一套（domain/authorization.LEVEL_BITS ↔ permissions/levels.ts）。"""

    errors: list[str] = []
    for name in ("CAP_READ", "CAP_EXPORT", "CAP_MANAGE"):
        errors += _same(name, (IAM_AUTHZ, py_value(IAM_AUTHZ, name)), (FE_LEVELS, ts_number(FE_LEVELS, name)))
    return errors


def check_opportunity_groups() -> list[str]:
    """市场机会一批约问「每批条数 × 它」组，任务设置抽屉按同一个数说明。"""

    return _same(
        "市场机会每条政策的组数",
        (POLICY_INTERPRETING, py_value(POLICY_INTERPRETING, "GROUPS_PER_POLICY")),
        (FE_AI_TAGGING, ts_number(FE_AI_TAGGING, "OPPORTUNITY_GROUPS_PER_POLICY")),
    )


def check_prose_chars() -> list[str]:
    """样本试跑对比：超过这么多字的说明文字措辞变了不算结果变了，前后端同一条线。"""

    return _same(
        "试跑对比的长文本字数",
        (AI_RUN_COMPARE, py_value(AI_RUN_COMPARE, "PROSE_CHARS")),
        (FE_SAMPLE_VIEW, ts_number(FE_SAMPLE_VIEW, "PROSE_CHARS")),
    )


def check_sample_chars_budget() -> list[str]:
    """政策服务取测试数据按这个字数截，AI 服务按同一个数拦：AI 那边小了，截好的数据照样被 413 退回。"""

    return _same(
        "取测试数据的总字数上限",
        (POLICY_SAMPLES, py_value(POLICY_SAMPLES, "CHARS_BUDGET")),
        (AI_BATCH_START, py_value(AI_BATCH_START, "ROWS_CHARS_MAX")),
    )


def check_pipeline_bytes() -> list[str]:
    """政策服务一批发出的字节数必须小于 AI 服务这个接口收的上限，否则整批被拒、天天失败。"""

    sent = py_value(POLICY_PIPELINE, "PIPELINE_ROWS_BUDGET")
    accepted = py_value(AI_MAIN, "PIPELINE_MAX_BYTES")
    if sent < accepted:
        return []
    return [f"打标一批的字节上限 {sent}（{POLICY_PIPELINE}）不小于 AI 服务收的上限 {accepted}（{AI_MAIN}）"]


def check_thinktank_scopes() -> list[str]:
    """智库数据范围：IAM 的范围资源和智库服务的取值一一对应，编码后缀、中文名都要一样。"""

    errors: list[str] = []
    for iam_name, prefix, service_name in (
        ("FILE_TYPE_SCOPES", "文件类型：", "FILE_TYPE_ITEMS"),
        ("INDUSTRY_TYPE_SCOPES", "行业类型：", "INDUSTRY_TYPE_ITEMS"),
    ):
        iam = tuple((slug, name.removeprefix(prefix)) for slug, name in py_value(IAM_THINKTANK, iam_name))
        service = py_value(THINKTANK_SCOPES, service_name)
        errors += _same(f"智库范围 {service_name}", (IAM_THINKTANK, iam), (THINKTANK_SCOPES, service))
    return errors


def check_provinces() -> list[str]:
    """省份清单各服务都写了一份：智库三份（码表种子、码表取不到时的内置列表、范围枚举）要完全一样；
    政策服务两份差在「全国」：取测试数据的标准省份比图表归并多一个「全国」。"""

    thinktank = {
        CODEBOOK_THINKTANK: py_tuple_after(CODEBOOK_THINKTANK, r'dict_type="provinces".*?seed_values='),
        THINKTANK_CODEBOOK: py_tuple_after(THINKTANK_CODEBOOK, r'"provinces":\s*'),
        THINKTANK_SCOPES: py_value(THINKTANK_SCOPES, "PROVINCES"),
    }
    errors: list[str] = []
    (base_rel, base), *others = thinktank.items()
    for rel, values in others:
        errors += _same("智库省份清单", (base_rel, base), (rel, values))
    chart = py_value(POLICY_PROVINCES, "PROVINCES")
    standard = tuple(name for name in py_value(POLICY_SAMPLES, "STANDARD_PROVINCES") if name != "全国")
    errors += _same(
        "政策省份清单（去掉全国）",
        (POLICY_PROVINCES, tuple(sorted(chart))),
        (POLICY_SAMPLES, tuple(sorted(standard))),
    )
    return errors


def check_template_field_aliases() -> list[str]:
    """打标模板的输出字段别名：任务设置保存时后端按它拦，提示词编辑页前端按它实时提示，两边认的写法要一样。"""

    rules = py_constants(POLICY_RULES)
    backend = py_value(POLICY_CONTRACT, "FIELD_ALIASES", seed={k: rules[k] for k in ("TYPE_FIELD", "TYPE_FIELDS")})
    left = {key: tuple(sorted(values)) for key, values in backend.items()}
    right = {key: tuple(sorted(values)) for key, values in ts_string_lists(FE_TASK_FIT, "FIELD_ALIASES").items()}
    return _same("模板输出字段别名", (POLICY_CONTRACT, left), (FE_TASK_FIT, right))


CHECKS: tuple[Callable[[], list[str]], ...] = (
    check_level_bits,
    check_opportunity_groups,
    check_prose_chars,
    check_sample_chars_budget,
    check_pipeline_bytes,
    check_thinktank_scopes,
    check_provinces,
    check_template_field_aliases,
)


def run_checks(checks: tuple[Callable[[], list[str]], ...] = CHECKS) -> list[str]:
    errors: list[str] = []
    for check in checks:
        try:
            errors += check()
        except ContractReadError as exc:
            errors.append(f"{check.__name__}：{exc}")
    return errors


def main() -> int:
    errors = run_checks()
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        print(f"跨文件约定不一致 {len(errors)} 处（见 scripts/check_contracts.py）", file=sys.stderr)
        return 1
    print(f"contracts_ok（{len(CHECKS)} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
