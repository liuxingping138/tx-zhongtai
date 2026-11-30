"""平台概览 3 工作表 Excel 导出：总览汇总、模块与页面明细、员工活跃明细。"""

from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from platform_common.excel import active_worksheet, append_text_row

from app.domain.overview import format_duration_cn

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_HEADER_FILL = PatternFill(start_color="EEF3FF", end_color="EEF3FF", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="1E429F")


def _style_header(sheet: Worksheet, headers: list[str], widths: list[int]) -> None:
    append_text_row(sheet, headers)
    for idx, width in enumerate(widths, start=1):
        cell = sheet.cell(row=1, column=idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        sheet.column_dimensions[get_column_letter(idx)].width = width
    sheet.freeze_panes = "A2"


def export_overview_xlsx(dashboard: dict[str, Any]) -> tuple[bytes, str]:
    book = Workbook()
    window = dashboard["window"]
    kpis = dashboard["kpis"]

    # Sheet 1: 总览汇总
    s1 = active_worksheet(book)
    s1.title = "总览汇总"
    _style_header(s1, ["指标项", "数值", "说明"], [22, 20, 40])
    summary_rows = [
        ("统计周期", f"{window['date_from']} 至 {window['date_to']}", f"共 {window['days']} 天"),
        ("当前在线人数", f"{kpis['online_users']} 人", f"活跃会话 {kpis['active_sessions']} 个"),
        ("访问人数（UV）", f"{kpis['uv']} / {kpis['total_accounts']} 人", f"全员活跃率 {kpis['active_rate']}%"),
        ("页面浏览量（PV）", f"{kpis['pv']} 次", f"较上期 {kpis['pv_delta_pct']}%"),
        (
            "有效在线时长",
            format_duration_cn(int(kpis["duration_seconds"])),
            f"人均日活跃 {format_duration_cn(int(kpis['avg_daily_duration_seconds']))}",
        ),
        ("业务操作次数", f"{kpis['action_count']} 次", f"较上期 {kpis['action_delta_pct']}%"),
    ]
    for row in summary_rows:
        append_text_row(s1, list(row))

    # Sheet 2: 模块与页面明细
    s2 = book.create_sheet("模块与页面明细")
    _style_header(
        s2,
        ["一级模块", "具体页面", "访问人数（UV）", "页面浏览量（PV）", "有效停留时长", "业务操作次数"],
        [16, 26, 16, 16, 18, 16],
    )
    for mod in dashboard["modules"]:
        append_text_row(
            s2,
            [
                mod["name"],
                "（模块合计）",
                mod["uv"],
                mod["pv"],
                format_duration_cn(int(mod["duration_seconds"])),
                mod["actions"],
            ],
        )
        for page in mod["pages"]:
            append_text_row(
                s2,
                [
                    mod["name"],
                    page["title"],
                    page["uv"],
                    page["pv"],
                    format_duration_cn(int(page["duration_seconds"])),
                    "-",
                ],
            )

    # Sheet 3: 员工活跃明细
    s3 = book.create_sheet("员工活跃明细")
    _style_header(
        s3,
        ["姓名", "用户名", "角色", "当前状态", "活跃天数", "有效在线时长", "页面浏览量", "业务操作", "主要去向"],
        [14, 16, 20, 14, 14, 18, 14, 12, 38],
    )
    for emp in dashboard["employees"]:
        places = (
            "；".join(f"{p['module_name']}·{p['page_title']}({p['pct']}%)" for p in emp["top_places"][:2])
            or "周期内暂无访问"
        )
        append_text_row(
            s3,
            [
                emp["display_name"],
                emp["username"],
                "、".join(emp["roles"]) or "未分配角色",
                f"在线({emp['current_page_title']})" if emp["online"] else "离线",
                f"{emp['active_days']} / {emp['max_days']} 天",
                format_duration_cn(int(emp["duration_seconds"])),
                emp["pv"],
                emp["actions"],
                places,
            ],
        )

    buf = BytesIO()
    book.save(buf)
    filename = f"平台概览_{window['date_from']}_{window['date_to']}.xlsx"
    return buf.getvalue(), filename
