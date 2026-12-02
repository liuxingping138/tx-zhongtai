"""部门查询。部门表很小（几十行），整表读进来在内存里拼树，不写递归 SQL。"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import UserStatus
from app.domain.models import Department, User


async def list_all(session: AsyncSession) -> list[Department]:
    stmt = select(Department).order_by(Department.sort_order, Department.name)
    return list((await session.scalars(stmt)).all())


async def lock_all(session: AsyncSession) -> list[Department]:
    """改名、挪位置、删除前整表加锁：判重名、判成环都要看别的行，表小，锁全表最简单也不会死锁。"""

    stmt = select(Department).order_by(Department.id).with_for_update()
    return list((await session.scalars(stmt)).all())


async def get(session: AsyncSession, department_id: uuid.UUID) -> Department | None:
    return (await session.scalars(select(Department).where(Department.id == department_id))).one_or_none()


async def live_user_counts(session: AsyncSession) -> dict[uuid.UUID, int]:
    """每个部门直属的未删除账号数（不含下级部门）。"""

    stmt = (
        select(User.department_id, func.count())
        .where(User.department_id.is_not(None), User.status != UserStatus.DELETED)
        .group_by(User.department_id)
    )
    return {dept_id: int(count) for dept_id, count in (await session.execute(stmt)).all()}


async def has_live_users(session: AsyncSession, department_id: uuid.UUID) -> bool:
    stmt = select(User.id).where(User.department_id == department_id, User.status != UserStatus.DELETED).limit(1)
    return (await session.scalars(stmt)).first() is not None


async def user_departments(session: AsyncSession, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """这些人各自的部门 id；没分配部门的不在结果里。已删除的账号也照查：操作日志里还要看得出他当时在哪个部门。"""

    if not user_ids:
        return {}
    stmt = select(User.id, User.department_id).where(User.id.in_(user_ids), User.department_id.is_not(None))
    rows = (await session.execute(stmt)).tuples().all()
    return {user_id: dept_id for user_id, dept_id in rows if dept_id is not None}


async def member_ids(
    session: AsyncSession, department_ids: Iterable[uuid.UUID], *, include_none: bool
) -> list[uuid.UUID]:
    """在这些部门里的账号（含已删除的：操作日志按部门筛时，删了的人做过的事也要算进原部门）。

    include_none 时连没分配部门的账号一起给。
    """

    clauses = []
    wanted = sorted(set(department_ids))
    if wanted:
        clauses.append(User.department_id.in_(wanted))
    if include_none:
        clauses.append(User.department_id.is_(None))
    if not clauses:
        return []
    return list((await session.scalars(select(User.id).where(or_(*clauses)).order_by(User.id))).all())


async def users_by_ids(session: AsyncSession, user_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, User]:
    """部门负责人的账号（含已删除的，由调用方决定怎么显示）。"""

    wanted = sorted(set(user_ids))
    if not wanted:
        return {}
    rows = (await session.scalars(select(User).where(User.id.in_(wanted)))).all()
    return {row.id: row for row in rows}


async def clear_leader(session: AsyncSession, user_id: uuid.UUID) -> None:
    """账号删除时：他负责的部门改成没有负责人。"""

    await session.execute(update(Department).where(Department.leader_id == user_id).values(leader_id=None))


def add(session: AsyncSession, department: Department) -> None:
    session.add(department)


async def remove(session: AsyncSession, department: Department) -> None:
    await session.delete(department)
