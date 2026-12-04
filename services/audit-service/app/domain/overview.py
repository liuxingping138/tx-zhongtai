"""平台概览核心领域模型：时间窗口、模块目录、动作可读化与时长格式化。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Literal

from platform_common.errors import ApiError, ErrorCode

_UUID_SEGMENT_RE = re.compile(
    r"\s*/\s*(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{32})\b"
)

BEIJING_TZ = timezone(timedelta(hours=8))
ONLINE_WINDOW_SECONDS = 300
MAX_VISIT_DURATION_SECONDS = 86_400
MAX_CUSTOM_WINDOW_DAYS = 366
MIN_OVERVIEW_DATE = date(2000, 1, 1)
MAX_OVERVIEW_DATE = date(2100, 12, 31)
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600

PresetKey = Literal["today", "7d", "30d", "month", "custom"]
GranularityKey = Literal["hour", "day"]

MODULE_CATALOG: tuple[tuple[str, str], ...] = (
    ("thinktank", "智库"),
    ("policy", "政策"),
    ("tender", "招中标"),
    ("ai", "AI提问"),
    ("codebook", "码表管理"),
    ("system", "系统管理"),
    ("overview", "概览"),
)
MODULE_NAME_BY_KEY: dict[str, str] = dict(MODULE_CATALOG)
BUSINESS_MODULE_KEYS: tuple[str, ...] = ("thinktank", "policy", "tender", "ai", "codebook", "system")

# 认证/权限拒绝等非业务干活事件不计入「业务操作次数」
NON_BUSINESS_ACTIONS: frozenset[str] = frozenset(
    {
        "login",
        "logout",
        "logout_all",
        "password_change",
        "refresh",
        "login_failed",
        "authz_denied",
        "session_revoked",
        "token_replay",
    }
)

ACTION_LABEL_MAP: dict[str, str] = {
    "create": "新增记录",
    "update": "编辑更新",
    "delete": "删除记录",
    "export": "导出数据",
    "export_undefined": "导出未定义清单",
    "import": "批量导入",
    "preview": "预览文档",
    "download": "下载文件",
    "favorite": "收藏/取消收藏",
    "upload_tags": "批量上传标签",
    "decide": "审核场景候选",
    "ask": "试发 AI 提问",
    "run": "运行批量任务",
    "stop": "停止批量任务",
    "publish": "模板上线/下线",
    "sync": "同步配置规则",
    "execute": "手动执行任务",
    "grant": "变更权限配置",
    "reset_password": "重置密码",
    "revoke_sessions": "强制下线会话",
}


@dataclass(frozen=True)
class VisitRecordInput:
    visit_key: str
    user_id: str
    username: str
    display_name: str
    session_id: str
    module_key: str
    page_path: str
    page_title: str
    duration_seconds: int
    now_utc: datetime


@dataclass(frozen=True)
class OverviewQuery:
    preset: str = "7d"
    date_from: date | None = None
    date_to: date | None = None
    module_key: str | None = None
    hide_admin: bool = True


@dataclass(frozen=True)
class OverviewWindow:
    preset: PresetKey
    date_from: str
    date_to: str
    days: int
    granularity: GranularityKey
    start_utc: datetime
    end_utc: datetime
    prev_start_utc: datetime
    prev_end_utc: datetime
    bucket_labels: tuple[str, ...]
    # 日桶的写法：窗口跨年时带上年份，否则 366 天的窗口里两个「11-30」会并成一个桶
    day_format: str = "%m-%d"


def _bj_start_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=BEIJING_TZ).astimezone(UTC)


def _day_format(start_day: date, end_day: date) -> str:
    return "%m-%d" if start_day.year == end_day.year else "%Y-%m-%d"


def _build_buckets(start_day: date, end_day: date, granularity: GranularityKey, now_bj: datetime) -> tuple[str, ...]:
    if granularity == "hour":
        # 只有今天才截到当前小时（至少画到 8 点）；查过去的某一天要 24 个小时都在，否则晚上的访问被丢掉
        max_hour = max(now_bj.hour, 8) if start_day == now_bj.date() else 23
        return tuple(f"{h:02d}时" for h in range(0, max_hour + 1))
    fmt = _day_format(start_day, end_day)
    days: list[str] = []
    cur = start_day
    while cur <= end_day:
        days.append(cur.strftime(fmt))
        cur += timedelta(days=1)
    return tuple(days)


def validate_overview_dates(date_from: date | None = None, date_to: date | None = None) -> None:
    if date_from is not None and not (MIN_OVERVIEW_DATE <= date_from <= MAX_OVERVIEW_DATE):
        raise ApiError("开始日期须在 2000-01-01 至 2100-12-31 之间", code=ErrorCode.VALIDATION_ERROR, http_status=422)
    if date_to is not None and not (MIN_OVERVIEW_DATE <= date_to <= MAX_OVERVIEW_DATE):
        raise ApiError("结束日期须在 2000-01-01 至 2100-12-31 之间", code=ErrorCode.VALIDATION_ERROR, http_status=422)


def resolve_overview_window(
    *,
    preset: str = "7d",
    date_from: date | None = None,
    date_to: date | None = None,
    now_utc: datetime | None = None,
) -> OverviewWindow:
    now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    now_bj = now.astimezone(BEIJING_TZ)
    today = now_bj.date()

    validate_overview_dates(date_from, date_to)

    if date_from is not None and date_to is not None:
        start_day, end_day = (date_from, date_to) if date_from <= date_to else (date_to, date_from)
        if (end_day - start_day).days + 1 > MAX_CUSTOM_WINDOW_DAYS:
            start_day = end_day - timedelta(days=MAX_CUSTOM_WINDOW_DAYS - 1)
        resolved_preset: PresetKey = "custom"
    elif preset == "today":
        start_day, end_day, resolved_preset = today, today, "today"
    elif preset == "30d":
        start_day, end_day, resolved_preset = today - timedelta(days=29), today, "30d"
    elif preset == "month":
        start_day, end_day, resolved_preset = today.replace(day=1), today, "month"
    else:
        start_day, end_day, resolved_preset = today - timedelta(days=6), today, "7d"

    days = (end_day - start_day).days + 1
    granularity: GranularityKey = "hour" if days == 1 else "day"
    start_utc = _bj_start_utc(start_day)
    end_utc = _bj_start_utc(end_day + timedelta(days=1))
    span = end_utc - start_utc
    prev_end_utc = start_utc
    prev_start_utc = start_utc - span

    return OverviewWindow(
        preset=resolved_preset,
        date_from=start_day.isoformat(),
        date_to=end_day.isoformat(),
        days=days,
        granularity=granularity,
        start_utc=start_utc,
        end_utc=end_utc,
        prev_start_utc=prev_start_utc,
        prev_end_utc=prev_end_utc,
        bucket_labels=_build_buckets(start_day, end_day, granularity, now_bj),
        day_format=_day_format(start_day, end_day),
    )


def bucket_label_for_utc(ts_utc: datetime, granularity: GranularityKey, day_format: str = "%m-%d") -> str:
    bj = ts_utc.astimezone(BEIJING_TZ)
    return f"{bj.hour:02d}时" if granularity == "hour" else bj.strftime(day_format)


def normalize_module_key(raw: str | None, page_path: str | None = None) -> str:
    candidate = (raw or "").strip().lower().split(".", 1)[0]
    if candidate in MODULE_NAME_BY_KEY:
        return candidate
    if page_path:
        segment = page_path.strip().lstrip("/").split("/", 1)[0].lower()
        if segment in MODULE_NAME_BY_KEY:
            return segment
    return "other"


def module_display_name(module_key: str) -> str:
    return MODULE_NAME_BY_KEY.get(module_key, "其他")


def compute_delta_pct(current: float, previous: float) -> float | None:
    if previous <= 0:
        return 100.0 if current > 0 else 0.0
    return round(((current - previous) / previous) * 100.0, 1)


def format_duration_cn(seconds: int) -> str:
    if seconds <= 0:
        return "0 分钟"
    if seconds < SECONDS_PER_MINUTE:
        return "不足 1 分钟"
    mins = round(seconds / SECONDS_PER_MINUTE)
    if mins < SECONDS_PER_MINUTE:
        return f"{mins} 分钟"
    hours, rem = divmod(mins, SECONDS_PER_MINUTE)
    return f"{hours}小时 {rem}分" if rem else f"{hours}小时"


def humanize_audit_action(action_code: str | None, module_code: str | None, summary: str | None) -> str:
    clean_summary = _UUID_SEGMENT_RE.sub("", (summary or "").strip()).strip(" /")
    if clean_summary:
        return clean_summary
    act = (action_code or "").strip().lower()
    if act in ACTION_LABEL_MAP:
        return ACTION_LABEL_MAP[act]
    mod = (module_code or "").strip()
    return f"执行操作（{mod or act or '业务动作'}）"
