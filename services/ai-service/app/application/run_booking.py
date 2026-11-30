"""批量任务收尾时写进度和最后几笔流水（见 batch_execute._finish）。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.application.run_costs import Ledger, book
from app.core.database import SessionLocal
from app.domain.models import RUN_INTERRUPTED
from app.repositories import batch_runs as repo

logger = logging.getLogger("ai.batch")
FINISH_ATTEMPTS = 5
FINISH_RETRY_SECONDS = 2.0


async def final_write(run_id: str, ledger: Ledger, values: dict[str, Any]) -> bool:
    """写收尾状态并把还没记的流水记上，返回状态写上了没有。

    钱已经花出去了：任务被纠正成「中断」、这次的进度写不上，流水照样记。库抖一下也不能把最后一段的钱丢掉：
    原来这里提交失败，取走的流水和累计费用都没了、账单少算。失败把流水放回、隔一会儿再写，几次都不行才放弃
    （任务随后按心跳超时纠正成中断）。
    """

    for attempt in range(FINISH_ATTEMPTS):
        taken = ledger.take()
        try:
            async with SessionLocal() as session:
                written = await repo.update_if_running(session, run_id, values, also=(RUN_INTERRUPTED,))
                await book(session, run_id, taken)
                await session.commit()
                return written
        except Exception:
            ledger.restore(taken)
            logger.warning("batch_run_finish_write_failed run=%s attempt=%s", run_id, attempt + 1, exc_info=True)
            await asyncio.sleep(FINISH_RETRY_SECONDS * (attempt + 1))
    logger.error("batch_run_finish_unbooked run=%s", run_id)
    return False
