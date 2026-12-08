"""清理基础标签备注里旧的「AI 市场机会失败」说明，逻辑在 app.aitag.application.remark_cleanup。

在 policy-worker 容器里跑。默认只读，把每行改前、改后写成 Excel，不改库：
  python -m app.cli.clean_ai_remarks --out /tmp/remark_cleanup.xlsx
核对过 Excel 再加 --apply 写回（同样输出 Excel，作为改了哪些行的记录）：
  python -m app.cli.clean_ai_remarks --out /tmp/remark_cleanup_applied.xlsx --apply
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from app.aitag.application.remark_cleanup import run


def main() -> None:
    parser = argparse.ArgumentParser(description="清理备注里旧的「AI 市场机会失败」说明：默认只出 Excel，不改库")
    parser.add_argument("--out", type=Path, required=True, help="Excel 输出路径")
    parser.add_argument("--apply", action="store_true", help="写回数据库（不加只出报告）")
    args = parser.parse_args()
    content, summary = asyncio.run(run(apply=args.apply))
    args.out.write_bytes(content)
    head = "已写回：" if args.apply else "只读预览："
    print(head + "，".join(f"{name} {count}" for name, count in summary.items()))


if __name__ == "__main__":
    main()
