"""列出「是否解读」和规则对不上的基础标签，逻辑在 app.policy.application.need_interpret_report。

在 policy-worker 容器里跑，只读事务、不改库：
  python -m app.cli.report_need_interpret --out /tmp/need_interpret.xlsx
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from app.policy.application.need_interpret_report import report


def main() -> None:
    parser = argparse.ArgumentParser(description="「是否解读」和规则对不上的基础标签：写成 Excel，不改库")
    parser.add_argument("--out", type=Path, required=True, help="Excel 输出路径")
    args = parser.parse_args()
    content, summary = asyncio.run(report())
    args.out.write_bytes(content)
    print("，".join(f"{name} {count}" for name, count in summary.items()))


if __name__ == "__main__":
    main()
