"""三个库操作日志里的操作人 ID 汇总与改写（把旧系统导入的操作人 ID 换成 IAM 账号 ID 用）。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.statistics.repositories.overview import LOG_MODELS


@dataclass(frozen=True)
class ActorLogCount:
    actor_id: str
    actor_name: str
    logs: int


async def actor_log_counts(session: AsyncSession) -> list[ActorLogCount]:
    """按（操作人 ID, 姓名）统计三个库的日志条数。"""

    totals: dict[tuple[str, str], int] = {}
    for model in LOG_MODELS.values():
        stmt = select(model.actor_id, model.actor_name, func.count()).group_by(model.actor_id, model.actor_name)
        for actor_id, actor_name, cnt in (await session.execute(stmt)).all():
            key = (str(actor_id or ""), str(actor_name or "").strip())
            totals[key] = totals.get(key, 0) + int(cnt)
    return [ActorLogCount(actor_id=k[0], actor_name=k[1], logs=v) for k, v in totals.items()]


async def reassign_actor(session: AsyncSession, *, old_id: str, new_id: str) -> int:
    """把三个库日志里 old_id 的操作人 ID 改成 new_id，姓名不动。返回改了多少行。"""

    changed = 0
    for model in LOG_MODELS.values():
        result = await session.execute(update(model).where(model.actor_id == old_id).values(actor_id=new_id))
        changed += int(getattr(result, "rowcount", 0) or 0)
    return changed
