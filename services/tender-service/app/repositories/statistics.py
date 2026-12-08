"""所有统计仅取原始表，单天聚合避免跨分片全量 GROUP BY；已通过表只用来找哪些采集日有变动。"""

from collections.abc import Sequence
from datetime import date

from app.core.source import Reader, Row
from app.domain.fields import TABLES, Kind


def totals(reader: Reader, kind: Kind) -> int:
    return int(reader.select(f"SELECT COUNT(*) AS total FROM {TABLES[kind, '0']}")[0]["total"])  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数


def totals_passed(reader: Reader, kind: Kind) -> int:
    return int(reader.select(f"SELECT COUNT(*) AS total FROM {TABLES[kind, '1']}")[0]["total"])  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数


def daily(reader: Reader, kind: Kind, day: date) -> list[Row]:
    return reader.select(
        "SELECT purchaser_provname AS province, COUNT(*) AS total, "  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数
        "SUM(CASE WHEN project_status = '1' THEN 1 ELSE 0 END) AS processed "
        f"FROM {TABLES[kind, '0']} WHERE collect_date = %s GROUP BY purchaser_provname",
        (day.isoformat(),),
    )


def day_span(reader: Reader, kind: Kind, day: date) -> tuple[int, int | None, int | None]:
    """按 collect_date 索引取单日总行数与主键范围，走索引覆盖（通常几毫秒到 1 秒内）。"""
    rows = reader.select(
        "SELECT COUNT(*) AS total, MIN(id) AS min_id, MAX(id) AS max_id "  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数
        f"FROM {TABLES[kind, '0']} WHERE collect_date = %s",
        (day.isoformat(),),
    )
    if not rows:
        return 0, None, None
    row = rows[0]
    total = int(row.get("total") or 0)
    min_id = None if row.get("min_id") is None else int(row["min_id"])
    max_id = None if row.get("max_id") is None else int(row["max_id"])
    return total, min_id, max_id


def day_id_count(reader: Reader, kind: Kind, day: date, lo: int, hi: int) -> int:
    rows = reader.select(
        f"SELECT COUNT(*) AS total FROM {TABLES[kind, '0']} WHERE collect_date = %s AND id >= %s AND id <= %s",  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数
        (day.isoformat(), lo, hi),
    )
    return int(rows[0].get("total") or 0) if rows else 0


def daily_id_range(reader: Reader, kind: Kind, day: date, lo: int, hi: int) -> list[Row]:
    return reader.select(
        "SELECT purchaser_provname AS province, COUNT(*) AS total, "  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数
        "SUM(CASE WHEN project_status = '1' THEN 1 ELSE 0 END) AS processed "
        f"FROM {TABLES[kind, '0']} WHERE collect_date = %s AND id >= %s AND id <= %s GROUP BY purchaser_provname",
        (day.isoformat(), lo, hi),
    )


def earliest_collect_date(reader: Reader, kind: Kind) -> object:
    """原始表最早的采集日期（varchar，YYYY-MM-DD）。按 collect_date 索引取，空串、乱写的值被下界挡掉。"""
    rows = reader.select(
        f"SELECT MIN(collect_date) AS first FROM {TABLES[kind, '0']} WHERE collect_date >= %s",  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数
        ("2000-01-01",),
    )
    return rows[0]["first"] if rows else None


def approval_changes(reader: Reader, kind: Kind, since: str) -> list[Row]:
    """已通过表里这段时间新建或更新过的记录。两个时间列都有索引、表只有三十来万行。

    不用 DISTINCT：代理对多列去重支持不好，行数不多，在程序里去重。
    """
    return reader.select(
        f"SELECT project_content_id, collect_date FROM {TABLES[kind, '1']} "  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数
        "WHERE update_time >= %s OR create_time >= %s",
        (since, since),
    )


def raw_collect_dates(reader: Reader, kind: Kind, content_ids: Sequence[str]) -> list[Row]:
    """按项目 ID 回原始表取采集日期：已通过表上的采集日期不可靠（查正文时同样回原始表找）。

    唯一索引 (project_content_id, collect_date, project_status) 以项目 ID 开头，IN 查找走索引。
    """
    placeholders = ", ".join(["%s"] * len(content_ids))
    return reader.select(
        f"SELECT collect_date FROM {TABLES[kind, '0']} WHERE project_content_id IN ({placeholders})",  # noqa: S608  表名和列名来自固定白名单，筛选值全部绑定参数
        tuple(content_ids),
    )
