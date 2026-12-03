"""check_contracts 每一项都要真能发现两边不一致，读不到某一边时按失败报，不能空跑通过。"""

from __future__ import annotations

import shutil
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_contracts as contracts  # noqa: E402  先把脚本目录加进 sys.path 才能导入

FILES = sorted(
    {value for name, value in vars(contracts).items() if name.isupper() and isinstance(value, str) and "/" in value}
)
REAL_ROOT = contracts.ROOT


@contextmanager
def copied_repo() -> Iterator[Path]:
    """把约定涉及的文件拷到临时目录，改那里的副本，不碰仓库。"""

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel in FILES:
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REAL_ROOT / rel, target)
        contracts.ROOT = root
        try:
            yield root
        finally:
            contracts.ROOT = REAL_ROOT


def _replace(root: Path, rel: str, old: str, new: str) -> None:
    path = root / rel
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{rel} 里找不到 {old!r}，自测用例要跟着改"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


# 每项约定改坏一边的办法：(文件, 原文, 改成)。
DRIFTS: dict[str, tuple[str, str, str]] = {
    "check_level_bits": (contracts.FE_LEVELS, "CAP_MANAGE = 4", "CAP_MANAGE = 8"),
    "check_opportunity_groups": (contracts.POLICY_INTERPRETING, "GROUPS_PER_POLICY = 4", "GROUPS_PER_POLICY = 5"),
    "check_prose_chars": (contracts.FE_SAMPLE_VIEW, "PROSE_CHARS = 40", "PROSE_CHARS = 60"),
    "check_sample_chars_budget": (contracts.AI_BATCH_START, "ROWS_CHARS_MAX = 5_000_000", "ROWS_CHARS_MAX = 4_000_000"),
    "check_pipeline_bytes": (contracts.AI_MAIN, "PIPELINE_MAX_BYTES = 64 *", "PIPELINE_MAX_BYTES = 50 *"),
    "check_thinktank_scopes": (contracts.IAM_THINKTANK, '("culture", "行业类型：文旅")', '("tourism", "行业类型：文旅")'),
    "check_provinces": (contracts.THINKTANK_CODEBOOK, '"北京市",', ""),
    "check_template_field_aliases": (contracts.FE_TASK_FIT, "'政策市场机会'", "'市场机会描述'"),
}


def test_repo_is_consistent() -> None:
    assert contracts.run_checks() == []


def test_every_check_has_a_drift_case() -> None:
    assert {check.__name__ for check in contracts.CHECKS} == set(DRIFTS)


def test_each_check_reports_drift() -> None:
    by_name = {check.__name__: check for check in contracts.CHECKS}
    for name, (rel, old, new) in DRIFTS.items():
        with copied_repo() as root:
            assert contracts.run_checks((by_name[name],)) == [], f"{name} 在没改的副本上就报错"
            _replace(root, rel, old, new)
            assert contracts.run_checks((by_name[name],)), f"{name} 没发现 {rel} 被改了"


def test_missing_side_is_reported_not_skipped() -> None:
    with copied_repo() as root:
        (root / contracts.FE_SAMPLE_VIEW).unlink()
        errors = contracts.run_checks((contracts.check_prose_chars,))
        assert errors and "不存在" in errors[0]
    with copied_repo() as root:
        _replace(root, contracts.AI_RUN_COMPARE, "PROSE_CHARS = 40", "PROSE_LIMIT = 40")
        errors = contracts.run_checks((contracts.check_prose_chars,))
        assert errors and "读不到" in errors[0]


if __name__ == "__main__":
    test_repo_is_consistent()
    test_every_check_has_a_drift_case()
    test_each_check_reports_drift()
    test_missing_side_is_reported_not_skipped()
    print("contracts_selftest_ok")
