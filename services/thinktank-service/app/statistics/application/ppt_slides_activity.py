"""智库统计 5 页汇报 PPT 第 4～5 页（周期趋势、热门文档与活跃贡献）。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.presentation import Presentation as PresentationObj
from pptx.slide import Slide
from pptx.util import Inches

from app.statistics.application.ppt_charts import add_stacked_column_chart, add_trend_line_chart
from app.statistics.application.ppt_slides import PRESET_TEXT
from app.statistics.application.ppt_theme import (
    AMBER_600,
    BLUE_600,
    CONTENT_W,
    INK_400,
    INK_500,
    INK_700,
    INK_900,
    MARGIN_X,
    TABLE_HEAD,
    TEAL_700,
    WHITE,
    Box,
    TextStyle,
    add_card,
    add_slide_chrome,
    add_summary_strip,
    add_textbox,
    format_cell,
)

_GRANULARITY_TEXT: dict[str, str] = {
    "day": "按日",
    "week": "按周",
    "month": "按月",
    "quarter": "按季",
    "year": "按年",
}

_TOP_HIGHLIGHT_COUNT = 3
_DOC_METRIC_COL_START = 4
_DOC_TITLE_MAX_LEN = 24
_PEOPLE_METRIC_COL = 2


def build_trend_slide(prs: PresentationObj, data: dict[str, Any]) -> None:
    """第 4 页：周期上传与活跃趋势。"""

    trend: list[dict[str, Any]] = data["trend"]
    beh = data["behavior"]
    gran = _GRANULARITY_TEXT.get(str(data["granularity"]), "按周期")
    ratio_text = (
        f"{beh['previews'] / beh['downloads']:.1f} : 1"
        if int(beh["downloads"]) > 0
        else (f"{beh['previews']} 次纯在线预览" if int(beh["previews"]) > 0 else "暂无查阅记录")
    )
    peak = max(trend, key=lambda p: int(p["total_uploads"]), default=None)
    if peak:
        peak_detail = (
            f"资料 {peak['knowledge_uploads']} / 报告 {peak['reports_uploads']} / 方案 {peak['proposals_uploads']}"
        )
        peak_text = f"{peak['label']} 新增 {peak['total_uploads']} 份（{peak_detail}）"
    else:
        peak_text = "当前周期暂无新增上传"

    slide = add_slide_chrome(
        prs,
        kicker="智库资产与运营统计简报  ·  04 周期上传与活跃趋势",
        title=f"本期累计新增 {beh['uploads']:,} 份文档，在线预览 {beh['previews']:,} 次、下载 {beh['downloads']:,} 次",
        meta_pill=f"{gran}统计 · {PRESET_TEXT.get(str(data['window'].get('preset', '')), '自定义')}",
        page_num=4,
    )

    half_w = (CONTENT_W - 0.20) / 2
    chart_h = 4.62
    add_card(slide, Box(MARGIN_X, 1.24, half_w, chart_h), title="各周期新增上传（分库堆叠）")
    if trend:
        add_stacked_column_chart(slide, Box(MARGIN_X + 0.16, 1.72, half_w - 0.32, chart_h - 0.62), trend)
    else:
        add_textbox(
            slide,
            Box(MARGIN_X + 0.4, 3.2, half_w - 0.8, 0.5),
            "所选窗口暂无趋势数据",
            TextStyle(size=12, color=INK_400, align=PP_ALIGN.CENTER),
        )

    right_x = MARGIN_X + half_w + 0.20
    add_card(slide, Box(right_x, 1.24, half_w, chart_h), title="在线预览与原文件下载趋势", accent=TEAL_700)
    if trend:
        add_trend_line_chart(slide, Box(right_x + 0.16, 1.72, half_w - 0.32, chart_h - 0.62), trend)
    else:
        add_textbox(
            slide,
            Box(right_x + 0.4, 3.2, half_w - 0.8, 0.5),
            "所选窗口暂无趋势数据",
            TextStyle(size=12, color=INK_400, align=PP_ALIGN.CENTER),
        )

    callouts = [
        ("上传峰值周期", peak_text, BLUE_600),
        ("内容消费结构（预览 : 下载）", f"预览/下载比 {ratio_text}，在线阅读降低原文件扩散风险", TEAL_700),
        (
            "周期标签治理成效",
            f"累计完成 {beh['governance']:,} 次标签维护，活跃用户 {beh['active_users']:,} 人",
            AMBER_600,
        ),
    ]
    cw = (CONTENT_W - 0.28) / 3
    for idx, (k, v, accent) in enumerate(callouts):
        add_summary_strip(slide, Box(MARGIN_X + idx * (cw + 0.14), 6.02, cw, 0.92), f"{k}\n{v}", accent=accent)


def _merged_top_documents(top_docs: dict[str, list[dict[str, Any]]], limit: int = 6) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    items: list[dict[str, Any]] = []
    for key in ("preview", "download", "favorite"):
        for doc in top_docs.get(key, []):
            uid = (str(doc["library"]), str(doc["id"]))
            if uid in seen:
                continue
            seen.add(uid)
            items.append(doc)
    items.sort(key=lambda d: (int(d["previews"]) + int(d["downloads"]) * 2, int(d["favorites"])), reverse=True)
    return items[:limit]


def _add_people_card(
    slide: Slide,
    box: Box,
    header: tuple[str, str, RGBColor],
    rows: list[dict[str, Any]],
    metric_fn: Callable[[dict[str, Any]], str],
) -> None:
    title, subtitle, accent = header
    add_card(slide, box, title=title, subtitle=subtitle, accent=accent)
    if not rows:
        add_textbox(
            slide,
            Box(box.left + 0.3, box.top + box.height * 0.48, box.width - 0.6, 0.4),
            "当前窗口暂无人员记录",
            TextStyle(size=10.5, color=INK_400, align=PP_ALIGN.CENTER),
        )
        return
    tbl_shape = slide.shapes.add_table(
        len(rows) + 1,
        3,
        Inches(box.left + 0.18),
        Inches(box.top + 0.54),
        Inches(box.width - 0.36),
        Inches(box.height - 0.72),
    )
    tbl = tbl_shape.table
    tbl.columns[0].width = Inches(0.55)
    tbl.columns[1].width = Inches(1.35)
    tbl.columns[2].width = Inches(box.width - 0.36 - 1.90)
    for c_idx, h in enumerate(["排名", "姓名", "贡献统计"]):
        align = PP_ALIGN.RIGHT if c_idx == _PEOPLE_METRIC_COL else PP_ALIGN.LEFT
        format_cell(
            tbl.cell(0, c_idx), h, style=TextStyle(size=9.5, color=INK_700, bold=True, align=align), fill=TABLE_HEAD
        )
    for idx, actor in enumerate(rows, start=1):
        is_top = idx <= _TOP_HIGHLIGHT_COUNT
        format_cell(
            tbl.cell(idx, 0),
            str(idx),
            style=TextStyle(size=10, color=accent if is_top else INK_500, bold=is_top),
            fill=WHITE,
        )
        format_cell(
            tbl.cell(idx, 1), str(actor["name"]), style=TextStyle(size=10, color=INK_900, bold=True), fill=WHITE
        )
        format_cell(
            tbl.cell(idx, 2),
            metric_fn(actor),
            style=TextStyle(size=10, color=INK_700, align=PP_ALIGN.RIGHT),
            fill=WHITE,
        )


def build_ranking_slide(prs: PresentationObj, data: dict[str, Any]) -> None:
    """第 5 页：热门文档 Top 6 与贡献排行。"""

    slide = add_slide_chrome(
        prs,
        kicker="智库资产与运营统计简报  ·  05 热门文档与活跃贡献",
        title="热门文档复用情况与核心团队贡献排行",
        meta_pill="按预览 + 下载热度排序",
        page_num=5,
    )

    left_w = 7.50
    right_x = MARGIN_X + left_w + 0.20
    right_w = CONTENT_W - left_w - 0.20
    body_y, body_h = 1.24, 5.70

    add_card(
        slide, Box(MARGIN_X, body_y, left_w, body_h), title="周期热门文档 Top 6", subtitle="已按当前导出人数据范围过滤"
    )
    top_docs = _merged_top_documents(data["top_documents"], limit=6)
    if top_docs:
        tbl_shape = slide.shapes.add_table(
            len(top_docs) + 1, 6, Inches(MARGIN_X + 0.20), Inches(body_y + 0.58), Inches(left_w - 0.40), Inches(4.10)
        )
        tbl = tbl_shape.table
        for idx, w in enumerate([0.55, 0.85, 3.10, 0.90, 0.85, left_w - 0.40 - 6.25]):
            tbl.columns[idx].width = Inches(w)
        for c_idx, h in enumerate(["排名", "子库", "文档名称", "分类", "预览", "下载"]):
            align = PP_ALIGN.RIGHT if c_idx >= _DOC_METRIC_COL_START else PP_ALIGN.LEFT
            format_cell(
                tbl.cell(0, c_idx), h, style=TextStyle(size=10, color=INK_700, bold=True, align=align), fill=TABLE_HEAD
            )
        for idx, doc in enumerate(top_docs, start=1):
            raw_title = str(doc["title"])
            title_text = (
                raw_title if len(raw_title) <= _DOC_TITLE_MAX_LEN else f"{raw_title[: _DOC_TITLE_MAX_LEN - 1]}…"
            )
            vals = [
                str(idx),
                str(doc["library_label"]),
                title_text,
                str(doc["category"] or "—"),
                str(doc["previews"]),
                str(doc["downloads"]),
            ]
            for c_idx, val in enumerate(vals):
                align = PP_ALIGN.RIGHT if c_idx >= _DOC_METRIC_COL_START else PP_ALIGN.LEFT
                format_cell(
                    tbl.cell(idx, c_idx),
                    val,
                    style=TextStyle(
                        size=10,
                        color=INK_900 if c_idx in {0, 2} else INK_700,
                        bold=(c_idx == 0 and idx <= _TOP_HIGHLIGHT_COUNT),
                        align=align,
                    ),
                    fill=WHITE,
                )
    else:
        add_textbox(
            slide,
            Box(MARGIN_X + 0.5, body_y + 2.2, left_w - 1.0, 0.5),
            "当前窗口或授权范围内暂无热门文档记录",
            TextStyle(size=11.5, color=INK_400, align=PP_ALIGN.CENTER),
        )

    add_summary_strip(
        slide,
        Box(MARGIN_X + 0.20, body_y + 4.86, left_w - 0.40, 0.64),
        "权限说明：热门榜单严格遵循导出人当前的智库子库与二维数据范围授权，未授权文档自动跳过并顺位补齐。",
    )

    stack_h = (body_h - 0.16) / 2
    _add_people_card(
        slide,
        Box(right_x, body_y, right_w, stack_h),
        ("上传与治理贡献 Top 5", "按上传份数", BLUE_600),
        list(data["top_contributors"]["upload"])[:5],
        lambda a: f"{a['uploads']} 份 / {a['governance']} 治",
    )
    _add_people_card(
        slide,
        Box(right_x, body_y + stack_h + 0.16, right_w, stack_h),
        ("活跃查阅 Top 5", "预览 + 下载", TEAL_700),
        list(data["top_contributors"]["active"])[:5],
        lambda a: f"{int(a['previews']) + int(a['downloads'])} 次 · {a['active_days']} 天",
    )
