"""Compose 健康检查：执行进程的调度心跳是否新鲜。"""

import asyncio

from app.core.database import engine
from app.worker.scheduler import runner


async def main() -> None:
    healthy = await runner.healthy()
    await engine.dispose()
    if not healthy:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
