"""执行进程 leader 的停机顺序：持锁连接、心跳、清理循环用替身，只看在途任务有没有拿到收尾时间。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from app.worker import runner


class _LockConnection:
    def __init__(self) -> None:
        self.unlocked_while: list[bool] = []
        self.in_flight = False

    async def scalar(self, *_args: Any, **_kwargs: Any) -> bool:
        return True

    async def execute(self, statement: Any, *_args: Any, **_kwargs: Any) -> None:
        if "pg_advisory_unlock" in str(statement):
            self.unlocked_while.append(self.in_flight)

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


async def test_shutdown_waits_for_in_flight_runs_before_releasing_the_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """清理循环收到停机信号立刻返回：原来 lead 把它也算进 FIRST_COMPLETED，consume 留给在途行的收尾时间被跳过，
    任务被当场取消、锁也放了。"""

    connection = _LockConnection()
    claims = iter([("run-1", "manual")])
    outcome: list[str] = []
    started = asyncio.Event()

    @asynccontextmanager
    async def connect() -> AsyncIterator[_LockConnection]:
        yield connection

    async def claim(**_: Any) -> tuple[str, str] | None:
        return next(claims, None)

    async def execute(_run_id: str, *, shutdown: asyncio.Event) -> None:
        connection.in_flight = True
        started.set()
        try:
            await shutdown.wait()
            await asyncio.sleep(0.2)  # 在途行落账
            outcome.append("finished")
        except asyncio.CancelledError:
            outcome.append("cancelled")
            raise
        finally:
            connection.in_flight = False

    async def zero() -> int:
        return 0

    async def nothing() -> None:
        return None

    monkeypatch.setattr(runner, "engine", SimpleNamespace(connect=connect))
    monkeypatch.setattr(runner, "claim_next", claim)
    monkeypatch.setattr(runner, "execute", execute)
    monkeypatch.setattr(runner, "recover_orphans", zero)
    monkeypatch.setattr(runner, "prune_expired_runs", zero)
    monkeypatch.setattr(runner, "beat", nothing)
    monkeypatch.setattr(runner, "get_settings", lambda: SimpleNamespace(batch_max_running=3))

    stop = asyncio.Event()
    leader = asyncio.create_task(runner.lead(stop))
    await asyncio.wait_for(started.wait(), timeout=5)
    stop.set()
    await asyncio.wait_for(leader, timeout=5)

    assert outcome == ["finished"]
    assert connection.unlocked_while == [False]
