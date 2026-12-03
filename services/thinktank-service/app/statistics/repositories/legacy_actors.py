"""三个库操作日志里的操作人 ID、收藏里的用户 ID 汇总与改写（把旧系统导入的 ID 换成 IAM 账号 ID 用）。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.statistics.repositories.overview import FAV_MODELS, LOG_MODELS

# 历史收藏导入时没给账号对照的，用户 ID 存成「legacy:旧系统账号」（knowledge.application.seed_data）。
LEGACY_FAVORITE_PREFIX = "legacy:"


@dataclass(frozen=True)
class FavoriteCount:
    user_id: str
    favorites: int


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


async def legacy_favorite_counts(session: AsyncSession) -> list[FavoriteCount]:
    """三个库里用户 ID 还是「legacy:旧账号」的收藏，按用户 ID 计数。"""

    totals: dict[str, int] = {}
    for model in FAV_MODELS.values():
        stmt = (
            select(model.user_id, func.count())
            .where(model.user_id.startswith(LEGACY_FAVORITE_PREFIX, autoescape=True))
            .group_by(model.user_id)
        )
        for user_id, cnt in (await session.execute(stmt)).all():
            totals[str(user_id)] = totals.get(str(user_id), 0) + int(cnt)
    return [FavoriteCount(user_id=k, favorites=v) for k, v in totals.items()]


async def reassign_favorites(session: AsyncSession, *, old_user_id: str, new_user_id: str) -> int:
    """把三个库里 old_user_id 的收藏改到 new_user_id，返回改了多少行。

    主键是（用户, 文件）：新账号已经收藏过同一份的，旧的那条直接删掉，不然改过去撞主键整批回滚。
    """

    changed = 0
    for model in FAV_MODELS.values():
        already = select(model.file_id).where(model.user_id == new_user_id)
        await session.execute(
            delete(model)
            .where(model.user_id == old_user_id, model.file_id.in_(already))
            .execution_options(synchronize_session=False)
        )
        result = await session.execute(
            update(model)
            .where(model.user_id == old_user_id)
            .values(user_id=new_user_id)
            .execution_options(synchronize_session=False)
        )
        changed += int(getattr(result, "rowcount", 0) or 0)
    return changed
