"""统计表仓储：整天替换、按日期范围读。用假会话记下语句，按 PostgreSQL 方言编译核对。"""

from datetime import UTC, date, datetime

from sqlalchemy.dialects import postgresql

from app.repositories import stat_tables


class Result:
    def __init__(self, rows):
        self.rows = rows

    def tuples(self):
        return iter(self.rows)


class Session:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.statements = []

    async def execute(self, stmt, params=None):
        self.statements.append((stmt, params))
        return Result(self.rows)


def sql(stmt):
    return str(stmt.compile(dialect=postgresql.dialect()))


async def test_replace_day_deletes_inserts_and_upserts_the_day():
    session = Session()
    synced = datetime(2026, 11, 19, tzinfo=UTC)
    await stat_tables.replace_day(session, ("purchaser", date(2026, 11, 10)), [("北京", 3, 1), ("", 2, 0)], synced)
    delete, insert, upsert = session.statements
    assert sql(delete[0]).startswith("DELETE FROM tender_stat_daily")
    assert [row["province"] for row in insert[1]] == ["北京", ""]
    upsert_sql = sql(upsert[0])
    assert "INSERT INTO tender_stat_days" in upsert_sql and "ON CONFLICT (kind, collect_date) DO UPDATE" in upsert_sql
    assert upsert[0].compile(dialect=postgresql.dialect()).params["total"] == 5


async def test_replace_empty_day_still_marks_it_synced():
    session = Session()
    await stat_tables.replace_day(session, ("winbid", date(2026, 11, 10)), [], datetime(2026, 11, 19, tzinfo=UTC))
    assert len(session.statements) == 2
    assert "tender_stat_days" in sql(session.statements[1][0])


async def test_reads_map_rows_by_key():
    synced = datetime(2026, 11, 19, tzinfo=UTC)
    session = Session([("purchaser", date(2026, 11, 10), synced)])
    assert await stat_tables.synced_days(session) == {("purchaser", date(2026, 11, 10)): synced}
    assert await stat_tables.covered_days(session, date(2026, 11, 1), date(2026, 11, 30)) == {
        ("purchaser", date(2026, 11, 10)): synced
    }
    assert "tender_stat_days.collect_date >=" in sql(session.statements[-1][0])
    session = Session([("winbid", date(2026, 11, 10), "北京", 3, 1)])
    assert await stat_tables.daily_rows(session, date(2026, 11, 1), date(2026, 11, 30)) == [
        ("winbid", date(2026, 11, 10), "北京", 3, 1)
    ]
