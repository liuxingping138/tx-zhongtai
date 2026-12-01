"""智库统计 5 页汇报 PPT 第 1～3 页（资产总览、资料库分类、报告库与方案库）。"""

from __future__ import annotations

from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.presentation import Presentation as PresentationObj
from pptx.util import Inches

from app.statistics.application.ppt_charts import add_donut_chart, add_horizontal_bar_chart
from app.statistics.application.ppt_theme import (
    AMBER_600,
    BLUE_50,
    BLUE_600,
    CONTENT_W,
    GREEN_600,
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
    add_kpi_card,
    add_rect,
    add_slide_chrome,
    add_summary_strip,
    add_textbox,
    format_cell,
)

_LIB_COLOR: dict[str, RGBColor] = {
    "knowledge": BLUE_600,
    "reports": TEAL_700,
    "proposals": AMBER_600,
}

PRESET_TEXT: dict[str, str] = {
    "7d": "近 7 天",
    "30d": "近 30 天",
    "quarter": "本季度",
    "year": "今年以来",
    "all": "全部历史",
}


def _window_pill(data: dict[str, Any]) -> str:
    win = data["window"]
    preset_label = PRESET_TEXT.get(str(win.get("preset", "")), "自定义区间")
    date_from = win.get("date_from")
    date_to = win.get("date_to")
    if date_from and date_to:
        return f"{preset_label} · {date_from} ~ {date_to}"
    return f"{preset_label} · 截至 {date_to}"


def _fmt_delta(delta: float | None) -> str:
    if delta is None:
        return "暂无环比基期"
    arrow = "↑" if delta >= 0 else "↓"
    return f"环比 {arrow} {abs(delta):.1f}%"


def dim_map(dims: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(d["key"]): d for d in dims}


def top_items_with_other(dim: dict[str, Any] | None, *, max_bars: int, other_label: str) -> list[tuple[str, int]]:
    if not dim:
        return []
    items = [(str(i["name"]), int(i["count"])) for i in dim.get("items", []) if int(i["count"]) > 0]
    if len(items) <= max_bars:
        return items
    head = items[: max_bars - 1]
    tail_sum = sum(v for _, v in items[max_bars - 1 :])
    if tail_sum > 0:
        head.append((other_label, tail_sum))
    return head


def chips_line(dim: dict[str, Any] | None, *, limit: int = 4) -> str:
    if not dim or not dim.get("items"):
        return "暂无分类数据"
    parts = [f"{item['name']} {item['count']} 份 ({item['share_pct']}%)" for item in dim["items"][:limit]]
    return "  ·  ".join(parts)


def build_overview_slide(prs: PresentationObj, data: dict[str, Any]) -> None:
    """第 1 页：资产总览与分库概况。"""

    assets = data["assets"]
    beh = data["behavior"]
    libs: list[dict[str, Any]] = assets["libraries"]
    total = int(assets["total_files"])
    lead = max(libs, key=lambda item: int(item["files"]), default=None)
    lead_text = f"{lead['label']}占主导（{lead['share_pct']}%）" if lead and total > 0 else "暂未入库文档"
    headline = f"智库累计沉淀 {total:,} 份文档，{lead_text}，标签完善率达 {assets['defined_rate']}%"

    slide = add_slide_chrome(
        prs,
        kicker="智库资产与运营统计简报  ·  01 资产总览与分库概况",
        title=headline,
        meta_pill=_window_pill(data),
        page_num=1,
    )

    kpis = [
        ("累计文档总数", f"{total:,} 份", f"占用空间 {assets['total_size_display']}", BLUE_600),
        (
            "标签完善率",
            f"{assets['defined_rate']}%",
            f"已定义 {assets['defined_files']:,} / 未定义 {assets['undefined_files']:,}",
            GREEN_600,
        ),
        (
            "周期新增上传",
            f"+{beh['uploads']:,} 份",
            f"标签维护 {beh['governance']} 次 · {_fmt_delta(beh['uploads_delta_pct'])}",
            TEAL_700,
        ),
        (
            "在线预览 / 下载",
            f"{beh['previews']:,} / {beh['downloads']:,}",
            _fmt_delta(beh["previews_delta_pct"]),
            BLUE_600,
        ),
        ("周期活跃人数", f"{beh['active_users']:,} 人", f"新增收藏 {beh['favorites_added']:,} 次", AMBER_600),
    ]
    gap = 0.14
    card_w = (CONTENT_W - gap * 4) / 5
    for idx, (label, val, sub, accent) in enumerate(kpis):
        add_kpi_card(
            slide,
            Box(MARGIN_X + idx * (card_w + gap), 1.24, card_w, 1.12),
            label=label,
            value=val,
            sub=sub,
            accent=accent,
        )

    left_w = 4.45
    right_x = MARGIN_X + left_w + 0.18
    right_w = CONTENT_W - left_w - 0.18
    row2_y, row2_h = 2.52, 4.42

    add_card(slide, Box(MARGIN_X, row2_y, left_w, row2_h), title="三库文档占比", subtitle="原生可编辑圆环图")
    slices = [(str(lib["label"]), int(lib["files"]), _LIB_COLOR.get(str(lib["key"]), BLUE_600)) for lib in libs]
    add_donut_chart(slide, Box(MARGIN_X + 0.18, row2_y + 0.65, 2.35, 2.85), slices)
    add_textbox(
        slide,
        Box(MARGIN_X + 0.72, row2_y + 1.82, 1.26, 0.52),
        f"{total:,}\n份合计",
        TextStyle(size=12, color=INK_900, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE),
    )

    for idx, lib in enumerate(libs):
        ly = row2_y + 1.05 + idx * 0.84
        add_rect(slide, Box(MARGIN_X + 2.66, ly + 0.06, 0.13, 0.13), fill=_LIB_COLOR.get(str(lib["key"]), BLUE_600))
        add_textbox(slide, Box(MARGIN_X + 2.86, ly, 1.4, 0.25), str(lib["label"]), TextStyle(size=11.5, bold=True))
        add_textbox(
            slide,
            Box(MARGIN_X + 2.86, ly + 0.26, 1.4, 0.25),
            f"{int(lib['files']):,} 份 ({lib['share_pct']}%)",
            TextStyle(size=10, color=INK_500),
        )

    add_card(slide, Box(right_x, row2_y, right_w, row2_h), title="分库资产明细对比", subtitle=f"截至 {data['as_of']}")
    tbl_shape = slide.shapes.add_table(
        5, 5, Inches(right_x + 0.22), Inches(row2_y + 0.58), Inches(right_w - 0.44), Inches(2.65)
    )
    tbl = tbl_shape.table
    for idx, w in enumerate([1.45, 1.40, 1.20, 1.55, right_w - 0.44 - 5.60]):
        tbl.columns[idx].width = Inches(w)

    for c_idx, h in enumerate(["子库名称", "累计文档", "资产占比", "占用空间", "标签完善率"]):
        align = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
        format_cell(
            tbl.cell(0, c_idx), h, style=TextStyle(size=10.5, color=INK_700, bold=True, align=align), fill=TABLE_HEAD
        )

    for r_idx, lib in enumerate(libs, start=1):
        rate_str = f"{lib['defined_rate']}%" if int(lib["files"]) > 0 else "暂未入库"
        row_vals = [
            str(lib["label"]),
            f"{int(lib['files']):,}",
            f"{lib['share_pct']}%",
            str(lib["size_display"]),
            rate_str,
        ]
        for c_idx, text in enumerate(row_vals):
            align = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
            color = INK_900 if c_idx in {0, 1} else INK_700
            format_cell(
                tbl.cell(r_idx, c_idx),
                text,
                style=TextStyle(size=10.5, color=color, bold=(c_idx == 0), align=align),
                fill=WHITE,
            )

    tot_vals = ["全部三库合计", f"{total:,}", "100.0%", str(assets["total_size_display"]), f"{assets['defined_rate']}%"]
    for c_idx, text in enumerate(tot_vals):
        align = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
        format_cell(
            tbl.cell(4, c_idx), text, style=TextStyle(size=10.5, color=INK_900, bold=True, align=align), fill=BLUE_50
        )

    undef = int(assets["undefined_files"])
    note = (
        f"核心小结：当前待补齐标签文档 {undef:,} 份，可通过「导出未定义 → 回传标签」批量治理。"
        if undef > 0
        else "核心小结：三库全部文档均已完善分类标签，结构化治理达标。"
    )
    add_summary_strip(slide, Box(right_x + 0.22, row2_y + 3.45, right_w - 0.44, 0.72), note)


def build_knowledge_slide(prs: PresentationObj, data: dict[str, Any]) -> None:
    """第 2 页：资料库核心分类分布。"""

    dims = dim_map(data["library_dimensions"]["knowledge"])
    ft_top = top_items_with_other(dims.get("file_type"), max_bars=8, other_label="其他类型合计")
    ind_top = top_items_with_other(dims.get("industry"), max_bars=8, other_label="其他行业合计")
    know_lib = next((lib for lib in data["assets"]["libraries"] if lib["key"] == "knowledge"), {"files": 0})
    know_files = int(know_lib["files"])
    top_ft_name = ft_top[0][0] if ft_top else "暂无数据"
    top_ind_name = ind_top[0][0] if ind_top else "暂无"

    slide = add_slide_chrome(
        prs,
        kicker="智库资产与运营统计简报  ·  02 资料库核心分类分布",
        title=f"资料库聚焦「{top_ft_name}」等核心类型，行业维度以「{top_ind_name}」占比领先",
        meta_pill=f"资料库 · {know_files:,} 份文档",
        page_num=2,
    )

    half_w = (CONTENT_W - 0.20) / 2
    chart_h = 4.68
    add_card(slide, Box(MARGIN_X, 1.24, half_w, chart_h), title="文件类型分布（Top 8）", subtitle="按文件份数降序")
    if ft_top:
        add_horizontal_bar_chart(
            slide, Box(MARGIN_X + 0.16, 1.80, half_w - 0.34, chart_h - 0.72), ft_top, color=BLUE_600
        )
    else:
        add_textbox(
            slide,
            Box(MARGIN_X + 0.4, 3.3, half_w - 0.8, 0.5),
            "资料库暂无文档",
            TextStyle(size=12, color=INK_400, align=PP_ALIGN.CENTER),
        )

    right_x = MARGIN_X + half_w + 0.20
    add_card(
        slide,
        Box(right_x, 1.24, half_w, chart_h),
        title="行业类型分布（Top 8）",
        subtitle="不含「无」，多标签按项计入",
        accent=TEAL_700,
    )
    if ind_top:
        add_horizontal_bar_chart(
            slide, Box(right_x + 0.16, 1.80, half_w - 0.34, chart_h - 0.72), ind_top, color=TEAL_700
        )
    else:
        add_textbox(
            slide,
            Box(right_x + 0.4, 3.3, half_w - 0.8, 0.5),
            "暂无行业标签数据",
            TextStyle(size=12, color=INK_400, align=PP_ALIGN.CENTER),
        )

    strip_y, strip_h = 6.08, 0.86
    add_card(slide, Box(MARGIN_X, strip_y, half_w, strip_h), title="运营商归属分布", accent=BLUE_600)
    add_textbox(
        slide,
        Box(MARGIN_X + 0.22, strip_y + 0.46, half_w - 0.44, 0.30),
        chips_line(dims.get("operator"), limit=4),
        TextStyle(size=10, color=INK_700),
    )

    add_card(slide, Box(right_x, strip_y, half_w, strip_h), title="市场类别 & 重点区域", accent=TEAL_700)
    mkt = chips_line(dims.get("market"), limit=3)
    prov = chips_line(dims.get("province"), limit=2)
    add_textbox(
        slide,
        Box(right_x + 0.22, strip_y + 0.46, half_w - 0.44, 0.30),
        f"{mkt}   |   {prov}",
        TextStyle(size=10, color=INK_700),
    )
