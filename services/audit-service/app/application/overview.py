"""平台概览应用层：页面访问采集、全盘 KPI、活跃趋势与模块页面聚合。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from platform_common.clock import utcnow
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.overview_users import (
    build_employee_rows,
    build_online_users,
    build_user_footprint,
    ensure_utc,
    filter_events,
    latest_online_by_user,
    select_directory,
)
from app.core.iam_directory import AuthenticatedActor, DirectoryUser
from app.domain.models import AuditEvent, UserPageVisit
from app.domain.overview import (
    BUSINESS_MODULE_KEYS,
    MAX_VISIT_DURATION_SECONDS,
    ONLINE_WINDOW_SECONDS,
    OverviewQuery,
    OverviewWindow,
    VisitRecordInput,
    bucket_label_for_utc,
    compute_delta_pct,
    module_display_name,
    normalize_module_key,
    resolve_overview_window,
)
from app.repositories import visits as visits_repo

IGNORED_PATH_PREFIXES = ("/login", "/service-unavailable", "/change-password", "/forbidden", "/no-modules")
# 不属于任何一级模块、又不是这几个公共页面的路径不记：路径是前端报的，不收的话可以任意造页面刷 PV。
OTHER_MODULE_PATHS = frozenset({"/profile"})

__all__ = [
    "OverviewQuery",
    "PageVisitInput",
    "build_online_users",
    "build_overview_dashboard",
    "build_user_footprint",
    "record_page_visit",
]


@dataclass(frozen=True)
class PageVisitInput:
    visit_key: str
    page_path: str
    page_title: str
    module_key: str | None = None
    duration_seconds: int = 0


async def record_page_visit(
    session: AsyncSession,
    actor: AuthenticatedActor,
    payload: PageVisitInput,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    clean_path = (payload.page_path or "/").strip()[:255]
    if clean_path.startswith(IGNORED_PATH_PREFIXES):
        return {"recorded": False}
    module_key = normalize_module_key(None, clean_path)
    if module_key == "other" and clean_path not in OTHER_MODULE_PATHS:
        return {"recorded": False}
    record = VisitRecordInput(
        visit_key=payload.visit_key.strip()[:64],
        user_id=actor.user_id,
        username=actor.username,
        display_name=actor.display_name,
        session_id=actor.session_id,
        # 模块按路径第一段算，不信前端另报的 module_key：两者不一致时会把访问记到别的模块
        module_key=module_key,
        page_path=clean_path,
        page_title=(payload.page_title or clean_path).strip()[:128],
        duration_seconds=max(0, min(int(payload.duration_seconds), MAX_VISIT_DURATION_SECONDS)),
        now_utc=ensure_utc(now_utc or utcnow()),
    )
    row = await visits_repo.upsert_page_visit(session, record)
    if row is None:
        await session.rollback()
        return {"recorded": False}
    await session.commit()
    return {"recorded": True, "visit_key": row.visit_key, "duration_seconds": row.duration_seconds}


def _filter_visits(visits: list[UserPageVisit], *, allowed_user_ids: set[str] | None) -> list[UserPageVisit]:
    if allowed_user_ids is None:
        return visits
    return [v for v in visits if v.user_id in allowed_user_ids]


def _build_trend(window: OverviewWindow, visits: list[UserPageVisit], events: list[AuditEvent]) -> list[dict[str, Any]]:
    uv_sets: dict[str, set[str]] = {label: set() for label in window.bucket_labels}
    pv_map: dict[str, int] = dict.fromkeys(window.bucket_labels, 0)
    dur_map: dict[str, int] = dict.fromkeys(window.bucket_labels, 0)
    act_map: dict[str, int] = dict.fromkeys(window.bucket_labels, 0)

    for v in visits:
        lbl = bucket_label_for_utc(ensure_utc(v.entered_at), window.granularity, window.day_format)
        if lbl in pv_map:
            uv_sets[lbl].add(v.user_id)
            pv_map[lbl] += 1
            dur_map[lbl] += v.duration_seconds
    for ev in events:
        lbl = bucket_label_for_utc(ensure_utc(ev.occurred_at), window.granularity, window.day_format)
        if lbl in act_map and ev.actor_id:
            uv_sets[lbl].add(ev.actor_id)
            act_map[lbl] += 1

    return [
        {
            "label": label,
            "uv": len(uv_sets[label]),
            "pv": pv_map[label],
            "duration_seconds": dur_map[label],
            "actions": act_map[label],
        }
        for label in window.bucket_labels
    ]


def _build_modules(
    visits: list[UserPageVisit], events: list[AuditEvent], *, module_filter: str | None
) -> list[dict[str, Any]]:
    keys = (module_filter,) if module_filter and module_filter != "all" else BUSINESS_MODULE_KEYS
    mod_uv: dict[str, set[str]] = defaultdict(set)
    mod_pv: dict[str, int] = defaultdict(int)
    mod_dur: dict[str, int] = defaultdict(int)
    mod_act: dict[str, int] = defaultdict(int)
    page_uv: dict[tuple[str, str], set[str]] = defaultdict(set)
    page_pv: dict[tuple[str, str], int] = defaultdict(int)
    page_dur: dict[tuple[str, str], int] = defaultdict(int)
    page_title: dict[tuple[str, str], str] = {}

    for v in visits:
        mk = v.module_key
        mod_uv[mk].add(v.user_id)
        mod_pv[mk] += 1
        mod_dur[mk] += v.duration_seconds
        pk = (mk, v.page_path)
        page_uv[pk].add(v.user_id)
        page_pv[pk] += 1
        page_dur[pk] += v.duration_seconds
        page_title[pk] = v.page_title or v.page_path

    for ev in events:
        mk = normalize_module_key(ev.module_code)
        if ev.actor_id:
            mod_uv[mk].add(ev.actor_id)
        mod_act[mk] += 1

    modules_out: list[dict[str, Any]] = []
    for mk in keys:
        pages: list[dict[str, Any]] = [
            {
                "path": path,
                "title": page_title[(m, path)],
                "uv": len(page_uv[(m, path)]),
                "pv": page_pv[(m, path)],
                "duration_seconds": page_dur[(m, path)],
                "avg_duration_seconds": round(page_dur[(m, path)] / max(1, len(page_uv[(m, path)]))),
            }
            for (m, path) in page_pv
            if m == mk
        ]
        pages.sort(key=lambda item: (-item["duration_seconds"], -item["pv"], item["title"]))
        modules_out.append(
            {
                "key": mk,
                "name": module_display_name(mk),
                "uv": len(mod_uv[mk]),
                "pv": mod_pv[mk],
                "duration_seconds": mod_dur[mk],
                "actions": mod_act[mk],
                "pages": pages,
            }
        )
    modules_out.sort(key=lambda item: (-item["duration_seconds"], -item["pv"], item["name"]))
    return modules_out


async def build_overview_dashboard(
    session: AsyncSession,
    directory_users: list[DirectoryUser],
    query: OverviewQuery,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    now = ensure_utc(now_utc or utcnow())
    window = resolve_overview_window(preset=query.preset, date_from=query.date_from, date_to=query.date_to, now_utc=now)
    users = select_directory(directory_users, hide_admin=query.hide_admin)
    allowed_ids = {u.id for u in users}
    mod_filter = query.module_key if query.module_key and query.module_key != "all" else None

    visits = _filter_visits(
        await visits_repo.list_visits_in_range(
            session, start_utc=window.start_utc, end_utc=window.end_utc, module_key=mod_filter
        ),
        allowed_user_ids=allowed_ids,
    )
    events = filter_events(
        await visits_repo.list_business_events_in_range(
            session, start_utc=window.start_utc, end_utc=window.end_utc, module_key=mod_filter
        ),
        allowed_user_ids=allowed_ids,
        module_key=mod_filter,
    )
    # 上一期只用于环比，按人在库里汇总即可，不读明细。
    prev = (
        await visits_repo.period_totals(
            session, start_utc=window.prev_start_utc, end_utc=window.prev_end_utc, module_key=mod_filter
        )
    ).restricted(allowed_ids)
    recent_online = await visits_repo.list_recent_online_visits(
        session, since_utc=now - timedelta(seconds=ONLINE_WINDOW_SECONDS), module_key=mod_filter
    )
    online_map = latest_online_by_user(recent_online, allowed_user_ids=allowed_ids)
    latest_visit_map = await visits_repo.list_latest_visit_time_by_user(session)

    uv_set = {v.user_id for v in visits} | {ev.actor_id for ev in events if ev.actor_id}
    prev_uv_set = prev.users
    total_dur = sum(v.duration_seconds for v in visits)
    prev_dur = prev.duration_seconds
    total_accounts = len(users)
    active_sessions = sum(u.active_sessions for u in users if u.id in online_map)

    return {
        "window": {
            "preset": window.preset,
            "date_from": window.date_from,
            "date_to": window.date_to,
            "days": window.days,
            "granularity": window.granularity,
        },
        "kpis": {
            "online_users": len(online_map),
            "active_sessions": max(active_sessions, len(online_map)),
            "uv": len(uv_set),
            "total_accounts": total_accounts,
            "active_rate": round((len(uv_set) / total_accounts) * 100.0, 1) if total_accounts else 0.0,
            "uv_delta": len(uv_set) - len(prev_uv_set),
            "pv": len(visits),
            "pv_delta_pct": compute_delta_pct(len(visits), prev.pv),
            "duration_seconds": total_dur,
            "avg_daily_duration_seconds": round(total_dur / max(1, len(uv_set)) / max(1, window.days)) if uv_set else 0,
            "duration_delta_pct": compute_delta_pct(total_dur, prev_dur),
            "action_count": len(events),
            "action_delta_pct": compute_delta_pct(len(events), prev.actions),
        },
        "trend": _build_trend(window, visits, events),
        "modules": _build_modules(visits, events, module_filter=mod_filter),
        "employees": build_employee_rows(window, users, visits, events, online_map, latest_visit_map),
    }
