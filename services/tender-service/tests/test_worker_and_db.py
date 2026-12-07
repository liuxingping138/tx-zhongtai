"""tender-worker 入口、健康检查、Outbox 重放命令和本服务库的会话依赖。不连真实库。"""

import asyncio
import runpy

import pytest

from app.application import stat_sync
from app.core import database


class FakeSession:
    def __init__(self, *, in_transaction=True):
        self._in_transaction = in_transaction
        self.events = []

    def in_transaction(self):
        return self._in_transaction

    async def commit(self):
        self.events.append("commit")

    async def rollback(self):
        self.events.append("rollback")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


async def test_session_dependency_commits_inside_the_request_and_rolls_back_on_error(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(database, "SessionLocal", lambda: session)
    dependency = database.get_db_session()
    assert await anext(dependency) is session
    with pytest.raises(StopAsyncIteration):
        await anext(dependency)
    assert session.events == ["commit"]

    failing = FakeSession()
    monkeypatch.setattr(database, "SessionLocal", lambda: failing)
    dependency = database.get_db_session()
    await anext(dependency)
    with pytest.raises(RuntimeError):
        await dependency.athrow(RuntimeError("boom"))
    assert failing.events == ["rollback"]


async def test_database_readiness_is_false_when_unreachable(monkeypatch):
    class Broken:
        def connect(self):
            raise OSError("refused")

    monkeypatch.setattr(database, "engine", Broken())
    assert await database.check_database_ready() is False


async def test_worker_health_reflects_scheduler_heartbeat(monkeypatch):
    from app.worker import health

    disposed = []

    class Engine:
        async def dispose(self):
            disposed.append(True)

    monkeypatch.setattr(health, "engine", Engine())
    for healthy in (True, False):

        async def check(value=healthy):
            return value

        monkeypatch.setattr(health.runner, "healthy", check)
        if healthy:
            await health.main()
        else:
            with pytest.raises(SystemExit):
                await health.main()
    assert disposed == [True, True]


def test_worker_and_replay_entrypoints_start_their_loops(monkeypatch):
    from app.worker.scheduler import runner

    started = []

    async def fake_main():
        started.append("worker")

    async def fake_replay(*args, **kwargs):
        started.append(kwargs["service"])

    monkeypatch.setattr(runner, "main", fake_main)
    monkeypatch.setattr("platform_common.outbox.run_replay_cli", fake_replay)
    monkeypatch.setattr(asyncio, "run", lambda coro: asyncio.new_event_loop().run_until_complete(coro))
    runpy.run_module("app.worker", run_name="__main__")
    runpy.run_module("app.cli.outbox_replay", run_name="__main__")
    assert started == ["worker", "tender-service"]


def test_impossible_dates_are_skipped():
    assert stat_sync.as_date("2026-13-01") is None
