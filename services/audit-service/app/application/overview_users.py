"""平台概览用户维度聚合：员工明细表、在线动态与个人行为足迹时间轴。"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from platform_common.clock import utcnow
from platform_common.errors import NotFoundError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.iam_directory import DirectoryUser
from app.domain.models import AuditEvent, UserPageVisit
from app.domain.overview import (
    BEIJING_TZ,
    ONLINE_WINDOW_SECONDS,
    OverviewQuery,
    OverviewWindow,
    humanize_audit_action,
    module_display_name,
    normalize_module_key,
    resolve_overview_window,
)
from app.repositories import visits as visits_repo

MAX_TIMELINE_ITEMS = 40
TIMELINE_MATCH_PADDING_SECONDS = 60


def ensure_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def select_directory(users: list[DirectoryUser], *, hide_admin: bool) -> list[DirectoryUser]:
    return [u for u in users if u.status == "active" and not (hide_admin and u.is_admin)]


def filter_events(
    events: list[AuditEvent], *, allowed_user_ids: set[str] | None, module_key: str | None
) -> list[AuditEvent]:
    out: list[AuditEvent] = []
    for ev in events:
        uid = ev.actor_id or ""
        if allowed_user_ids is not None and uid not in allowed_user_ids:
            continue
        mod = normalize_module_key(ev.module_code)
        if module_key and module_key not in {"all", mod}:
            continue
        out.append(ev)
    return out


def latest_online_by_user(
    recent_visits: list[UserPageVisit], *, allowed_user_ids: set[str]
) -> dict[str, UserPageVisit]:
    latest: dict[str, UserPageVisit] = {}
    for visit in recent_visits:
        if visit.user_id not in allowed_user_ids:
            continue
        if visit.user_id not in latest:
            latest[visit.user_id] = visit
    return latest


def _build_top_places(user_visits: list[UserPageVisit]) -> list[dict[str, Any]]:
    total_dur = sum(v.duration_seconds for v in user_visits)
    total_pv = len(user_visits)
    if total_pv == 0:
        return []
    by_place: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for v in user_visits:
        slot = by_place[(v.module_key, v.page_path, v.page_title)]
        slot[0] += v.duration_seconds
        slot[1] += 1
    ranked = sorted(by_place.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0][2]))[:3]
    out: list[dict[str, Any]] = []
    for (mk, path, title), (dur, pv) in ranked:
        pct = round((dur / total_dur) * 100) if total_dur > 0 else round((pv / total_pv) * 100)
        out.append(
            {
                "module_key": mk,
                "module_name": module_display_name(mk),
                "page_path": path,
                "page_title": title,
                "duration_seconds": dur,
                "pv": pv,
                "pct": pct,
            }
        )
    return out


def build_employee_rows(
    window: OverviewWindow,
    users: list[DirectoryUser],
    visits: list[UserPageVisit],
    events: list[AuditEvent],
    online_map: dict[str, UserPageVisit],
    latest_visit_map: dict[str, datetime],
) -> list[dict[str, Any]]:
    visits_by_user: dict[str, list[UserPageVisit]] = defaultdict(list)
    events_by_user: dict[str, list[AuditEvent]] = defaultdict(list)
    for v in visits:
        visits_by_user[v.user_id].append(v)
    for ev in events:
        if ev.actor_id:
            events_by_user[ev.actor_id].append(ev)

    rows: list[dict[str, Any]] = []
    for u in users:
        uvs = visits_by_user.get(u.id, [])
        uevs = events_by_user.get(u.id, [])
        live = online_map.get(u.id)
        days_set = {ensure_utc(v.entered_at).astimezone(BEIJING_TZ).date() for v in uvs}
        days_set.update(ensure_utc(ev.occurred_at).astimezone(BEIJING_TZ).date() for ev in uevs)
        dur = sum(v.duration_seconds for v in uvs)
        candidates = [ts for ts in (latest_visit_map.get(u.id), u.last_seen_at, u.last_login_at) if ts is not None]
        last_active = max((ensure_utc(ts) for ts in candidates), default=None)
        rows.append(
            {
                "user_id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "roles": list(u.roles),
                "is_admin": u.is_admin,
                "online": live is not None,
                "current_module": live.module_key if live else None,
                "current_module_name": module_display_name(live.module_key) if live else None,
                "current_page_title": live.page_title if live else None,
                "live_stay_seconds": live.duration_seconds if live else 0,
                "active_days": len(days_set),
                "max_days": window.days,
                "duration_seconds": dur,
                "pv": len(uvs),
                "actions": len(uevs),
                "top_places": _build_top_places(uvs),
                "last_active_at": last_active.isoformat() if last_active else None,
            }
        )
    rows.sort(key=lambda r: (-r["duration_seconds"], -r["pv"], -r["actions"], r["display_name"]))
    return rows


async def build_online_users(
    session: AsyncSession,
    directory_users: list[DirectoryUser],
    *,
    module_key: str | None = None,
    hide_admin: bool = True,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    now = ensure_utc(now_utc or utcnow())
    users = select_directory(directory_users, hide_admin=hide_admin)
    by_id = {u.id: u for u in users}
    mod_filter = module_key if module_key and module_key != "all" else None
    recent = await visits_repo.list_recent_online_visits(
        session, since_utc=now - timedelta(seconds=ONLINE_WINDOW_SECONDS), module_key=mod_filter
    )
    online_map = latest_online_by_user(recent, allowed_user_ids=set(by_id))
    items: list[dict[str, Any]] = [
        {
            "user_id": uid,
            "username": by_id[uid].username,
            "display_name": by_id[uid].display_name,
            "roles": list(by_id[uid].roles),
            "module_key": visit.module_key,
            "module_name": module_display_name(visit.module_key),
            "page_path": visit.page_path,
            "page_title": visit.page_title,
            "stay_seconds": visit.duration_seconds,
            "last_active_at": ensure_utc(visit.last_active_at).isoformat(),
        }
        for uid, visit in online_map.items()
    ]
    items.sort(key=lambda x: x["last_active_at"], reverse=True)
    return {"total": len(items), "items": items}


def _merge_timeline(visits: list[UserPageVisit], events: list[AuditEvent], *, now: datetime) -> list[dict[str, Any]]:
    matched_event_ids: set[str] = set()
    timeline: list[dict[str, Any]] = []
    pad = timedelta(seconds=TIMELINE_MATCH_PADDING_SECONDS)
    online_cutoff = now - timedelta(seconds=ONLINE_WINDOW_SECONDS)

    latest_visit_key = visits[0].visit_key if visits else None
    for v in visits[:MAX_TIMELINE_ITEMS]:
        v_start = ensure_utc(v.entered_at)
        v_end = ensure_utc(v.last_active_at)
        related: list[str] = []
        for ev in events:
            ev_id = str(ev.event_id)
            if ev_id in matched_event_ids:
                continue
            ev_ts = ensure_utc(ev.occurred_at)
            if normalize_module_key(ev.module_code) == v.module_key and (v_start - pad) <= ev_ts <= (v_end + pad):
                matched_event_ids.add(ev_id)
                related.append(humanize_audit_action(ev.action_code, ev.module_code, ev.summary))
        desc = "；".join(dict.fromkeys(related[:4])) if related else "查阅页面内容与筛选浏览"
        timeline.append(
            {
                "started_at": v_start.isoformat(),
                "ended_at": v_end.isoformat(),
                "ongoing": v.visit_key == latest_visit_key and v_end >= online_cutoff,
                "duration_seconds": v.duration_seconds,
                "module_key": v.module_key,
                "module_name": module_display_name(v.module_key),
                "page_path": v.page_path,
                "page_title": v.page_title,
                "action_count": len(related),
                "description": desc,
            }
        )

    for ev in events:
        if len(timeline) >= MAX_TIMELINE_ITEMS:
            break
        if str(ev.event_id) in matched_event_ids:
            continue
        ev_ts = ensure_utc(ev.occurred_at)
        mk = normalize_module_key(ev.module_code)
        timeline.append(
            {
                "started_at": ev_ts.isoformat(),
                "ended_at": ev_ts.isoformat(),
                "ongoing": False,
                "duration_seconds": 0,
                "module_key": mk,
                "module_name": module_display_name(mk),
                "page_path": f"/{mk}",
                "page_title": module_display_name(mk),
                "action_count": 1,
                "description": humanize_audit_action(ev.action_code, ev.module_code, ev.summary),
            }
        )

    timeline.sort(key=lambda item: item["started_at"], reverse=True)
    return timeline[:MAX_TIMELINE_ITEMS]


async def build_user_footprint(
    session: AsyncSession,
    directory_users: list[DirectoryUser],
    user_id: str,
    query: OverviewQuery,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    target = next((u for u in directory_users if u.id == user_id), None)
    if target is None:
        raise NotFoundError("员工不存在")

    now = ensure_utc(now_utc or utcnow())
    window = resolve_overview_window(preset=query.preset, date_from=query.date_from, date_to=query.date_to, now_utc=now)
    mod_filter = query.module_key if query.module_key and query.module_key != "all" else None

    visits = await visits_repo.list_visits_in_range(
        session, start_utc=window.start_utc, end_utc=window.end_utc, module_key=mod_filter, user_id=user_id
    )
    events = filter_events(
        await visits_repo.list_business_events_in_range(
            session, start_utc=window.start_utc, end_utc=window.end_utc, user_id=user_id, module_key=mod_filter
        ),
        allowed_user_ids=None,
        module_key=mod_filter,
    )
    recent_online = await visits_repo.list_recent_online_visits(
        session, since_utc=now - timedelta(seconds=ONLINE_WINDOW_SECONDS), module_key=mod_filter
    )
    live = next((v for v in recent_online if v.user_id == user_id), None)

    days_set = {ensure_utc(v.entered_at).astimezone(BEIJING_TZ).date() for v in visits}
    days_set.update(ensure_utc(ev.occurred_at).astimezone(BEIJING_TZ).date() for ev in events)
    total_dur = sum(v.duration_seconds for v in visits)

    by_page: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for v in visits:
        slot = by_page[(v.module_key, v.page_path, v.page_title)]
        slot[0] += v.duration_seconds
        slot[1] += 1
    page_breakdown = [
        {
            "module_key": mk,
            "module_name": module_display_name(mk),
            "page_path": path,
            "page_title": title,
            "duration_seconds": dur,
            "pv": pv,
            "pct": round((dur / total_dur) * 100) if total_dur > 0 else round((pv / max(1, len(visits))) * 100),
        }
        for (mk, path, title), (dur, pv) in sorted(by_page.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))
    ]

    return {
        "window": {
            "preset": window.preset,
            "date_from": window.date_from,
            "date_to": window.date_to,
            "days": window.days,
        },
        "user": {
            "user_id": target.id,
            "username": target.username,
            "display_name": target.display_name,
            "roles": list(target.roles),
            "online": live is not None,
            "current_module_name": module_display_name(live.module_key) if live else None,
            "current_page_title": live.page_title if live else None,
            "live_stay_seconds": live.duration_seconds if live else 0,
        },
        "summary": {
            "duration_seconds": total_dur,
            "pv": len(visits),
            "actions": len(events),
            "active_days": len(days_set),
            "max_days": window.days,
        },
        "page_breakdown": page_breakdown,
        "timeline": _merge_timeline(visits, events, now=now),
    }
