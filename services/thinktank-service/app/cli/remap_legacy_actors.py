"""把旧系统导入的操作日志归到 IAM 账号上，修掉统计里同一个人出现两次。

默认只打印对照表、不改数据；核对后加 --apply 执行（一个事务）。

    python -m app.cli.remap_legacy_actors                          # 按新平台日志里出现过的姓名对
    python -m app.cli.remap_legacy_actors --iam-users users.csv    # 按 IAM 账号名单对（含还没在新平台用过智库的人）
    python -m app.cli.remap_legacy_actors --iam-users - < users.csv
    python -m app.cli.remap_legacy_actors --map '{"旧ID": "IAM账号ID"}' --apply
                                          # 手工对照（也可给 JSON 文件路径），优先于按姓名

账号名单是带表头的 CSV，列 id、display_name，从 iam_db 导出：
    SELECT id, display_name FROM iam_users WHERE status <> 'deleted'
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import sys
from pathlib import Path

from app.core.database import SessionLocal
from app.statistics.application.legacy_actors import STATUS_MAP, IamUser, RemapPlanRow, remap_legacy_actors


def load_iam_users(text: str) -> list[IamUser]:
    reader = csv.DictReader(io.StringIO(text))
    missing = {"id", "display_name"} - set(reader.fieldnames or [])
    if missing:
        raise SystemExit(f"账号名单缺少列：{', '.join(sorted(missing))}（要带表头 id,display_name）")
    return [IamUser(id=str(r["id"] or ""), display_name=str(r["display_name"] or "")) for r in reader]


def load_map(text: str) -> dict[str, str]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise SystemExit('--map 要是 JSON 对象：{"旧ID": "IAM账号ID"}')
    return {str(k): str(v) for k, v in data.items()}


def _read(arg: str) -> str:
    return sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8-sig")


def format_plan(plan: list[RemapPlanRow]) -> str:
    lines = ["状态\t旧ID\t日志条数\t旧姓名\tIAM账号ID\tIAM姓名\t说明"]
    lines.extend(
        "\t".join([p.status, p.legacy_id, str(p.logs), "/".join(p.names), p.target_id, p.target_name, p.reason])
        for p in plan
    )
    mapped = [p for p in plan if p.status == STATUS_MAP]
    lines.append(
        f"共 {len(plan)} 个旧ID：改写 {len(mapped)} 个（{sum(p.logs for p in mapped)} 条日志），"
        f"跳过 {len(plan) - len(mapped)} 个"
    )
    return "\n".join(lines)


async def main(*, apply: bool, iam_users: list[IamUser] | None, overrides: dict[str, str] | None) -> None:
    async with SessionLocal() as session:
        plan, changed = await remap_legacy_actors(session, apply=apply, iam_users=iam_users, overrides=overrides)
        print(format_plan(plan))
        if apply:
            await session.commit()
            print(f"已改写 {changed} 条日志")
        else:
            print("未改数据：核对无误后加 --apply 执行")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="把旧系统导入的操作日志归到 IAM 账号上")
    parser.add_argument("--apply", action="store_true", help="按对照表改写日志；不加只打印对照表")
    parser.add_argument("--iam-users", default="", help="IAM 账号名单 CSV（列 id,display_name），- 表示从标准输入读")
    parser.add_argument("--map", default="", help='手工对照：JSON 文件路径或直接写 JSON，{"旧ID": "IAM账号ID"}')
    args = parser.parse_args()
    users = load_iam_users(_read(args.iam_users)) if args.iam_users else None
    map_text = args.map if args.map.lstrip().startswith("{") else (_read(args.map) if args.map else "")
    mapping = load_map(map_text) if map_text else None
    asyncio.run(main(apply=args.apply, iam_users=users, overrides=mapping))
