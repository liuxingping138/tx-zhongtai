"""智库统计 5 页汇报 PPT 第 3 页（报告库与方案库核心分类，含空库自适应）。"""

from __future__ import annotations

from typing import Any

from pptx.enum.text import PP_ALIGN
from pptx.presentation import Presentation as PresentationObj
from pptx.slide import Slide

from app.statistics.application.ppt_charts import add_horizontal_bar_chart
from app.statistics.application.ppt_slides import chips_line, dim_map, top_items_with_other
from app.statistics.application.ppt_theme import (
    AMBER_50,
    AMBER_600,
    AMBER_700,
    AMBER_BORDER,
    BG_CANVAS,
    BLUE_600,
    BORDER,
    CONTENT_W,
    GREEN_600,
    INK_500,
    INK_700,
    INK_900,
    MARGIN_X,
    TEAL_50,
    TEAL_700,
    TEAL_BORDER,
    WHITE,
    Box,
    TextStyle,
    add_rect,
    add_slide_chrome,
    add_summary_strip,
    add_textbox,
)


def _add_empty_library_box(slide: Slide, box: Box, *, title: str, desc: str) -> None:
    add_rect(slide, box, fill=BG_CANVAS, line=BORDER, line_pt=1.0)
    add_textbox(
        slide,
        Box(box.left + 0.4, box.top + box.height * 0.32, box.width - 0.8, 0.35),
        title,
        TextStyle(size=13.5, color=INK_900, bold=True, align=PP_ALIGN.CENTER),
    )
    add_textbox(
        slide,
        Box(box.left + 0.5, box.top + box.height * 0.46, box.width - 1.0, 0.9),
        desc,
        TextStyle(size=10.5, color=INK_500, align=PP_ALIGN.CENTER),
    )


def build_reports_proposals_slide(prs: PresentationObj, data: dict[str, Any]) -> None:
    """第 3 页：报告库与方案库核心分类（空库时自动渲染空态说明卡）。"""

    libs_by_key = {str(lib["key"]): lib for lib in data["assets"]["libraries"]}
    rep = libs_by_key.get("reports", {"files": 0, "defined_rate": 0.0})
    prop = libs_by_key.get("proposals", {"files": 0, "defined_rate": 0.0})
    rep_dims = dim_map(data["library_dimensions"]["reports"])
    prop_dims = dim_map(data["library_dimensions"]["proposals"])
    win = data.get("proposal_win") or {}

    slide = add_slide_chrome(
        prs,
        kicker="智库资产与运营统计简报  ·  03 报告库与方案库核心分类",
        title="报告库沉淀项目交付成果，方案库重点聚焦政企投标与商机支撑",
        meta_pill=f"报告库 {int(rep['files']):,} 份 · 方案库 {int(prop['files']):,} 份",
        page_num=3,
    )

    half_w = (CONTENT_W - 0.22) / 2
    panel_y, panel_h = 1.24, 5.70

    add_rect(slide, Box(MARGIN_X, panel_y, half_w, panel_h), fill=WHITE, line=BORDER, line_pt=0.75)
    add_rect(slide, Box(MARGIN_X, panel_y, half_w, 0.58), fill=TEAL_50, line=TEAL_BORDER, line_pt=0.75)
    add_textbox(
        slide, Box(MARGIN_X + 0.22, panel_y + 0.12, 2.0, 0.34), "报告库", TextStyle(size=15, color=TEAL_700, bold=True)
    )
    rep_meta = (
        f"文档 {int(rep['files']):,} 份  ·  完善率 {rep['defined_rate']}%" if int(rep["files"]) > 0 else "当前 0 份"
    )
    add_textbox(
        slide,
        Box(MARGIN_X + half_w - 3.0, panel_y + 0.14, 2.78, 0.30),
        rep_meta,
        TextStyle(size=10.5, color=INK_700, bold=True, align=PP_ALIGN.RIGHT),
    )

    if int(rep["files"]) > 0:
        rep_types = top_items_with_other(rep_dims.get("report_type"), max_bars=6, other_label="其他报告类型")
        add_textbox(
            slide,
            Box(MARGIN_X + 0.22, panel_y + 0.72, 3.0, 0.24),
            "报告类型分布（Top 6）",
            TextStyle(size=11, color=INK_700, bold=True),
        )
        if rep_types:
            add_horizontal_bar_chart(
                slide, Box(MARGIN_X + 0.18, panel_y + 1.00, half_w - 0.36, 3.45), rep_types, color=TEAL_700
            )
        rep_ind = chips_line(rep_dims.get("industry"), limit=3)
        rep_dept = chips_line(rep_dims.get("delivery_dept"), limit=3)
        add_summary_strip(
            slide,
            Box(MARGIN_X + 0.22, panel_y + 4.62, half_w - 0.44, 0.88),
            f"核心行业赛道：{rep_ind}\n交付部门 Top3：{rep_dept}",
            accent=TEAL_700,
        )
    else:
        _add_empty_library_box(
            slide,
            Box(MARGIN_X + 0.26, panel_y + 0.86, half_w - 0.52, panel_h - 1.12),
            title="报告库当前暂无已上传文档",
            desc="上传交付报告并维护「报告类型 / 行业赛道 / 交付部门」标签后，此处将自动生成分类分布图。",
        )

    rx = MARGIN_X + half_w + 0.22
    add_rect(slide, Box(rx, panel_y, half_w, panel_h), fill=WHITE, line=BORDER, line_pt=0.75)
    add_rect(slide, Box(rx, panel_y, half_w, 0.58), fill=AMBER_50, line=AMBER_BORDER, line_pt=0.75)
    add_textbox(
        slide, Box(rx + 0.22, panel_y + 0.12, 2.0, 0.34), "方案库", TextStyle(size=15, color=AMBER_700, bold=True)
    )
    prop_meta = (
        f"文档 {int(prop['files']):,} 份  ·  完善率 {prop['defined_rate']}%" if int(prop["files"]) > 0 else "当前 0 份"
    )
    add_textbox(
        slide,
        Box(rx + half_w - 3.0, panel_y + 0.14, 2.78, 0.30),
        prop_meta,
        TextStyle(size=10.5, color=INK_700, bold=True, align=PP_ALIGN.RIGHT),
    )

    if int(prop["files"]) > 0:
        win_boxes = [
            ("已中标方案", f"{int(win.get('won', 0))} 份", GREEN_600),
            ("跟进 / 评审中", f"{int(win.get('pending', 0))} 份", AMBER_600),
            ("中标率", f"{win.get('win_rate', 0)}%", BLUE_600),
        ]
        wb_w = (half_w - 0.68) / 3
        for idx, (lbl, val, accent) in enumerate(win_boxes):
            b = Box(rx + 0.22 + idx * (wb_w + 0.12), panel_y + 0.74, wb_w, 0.72)
            add_rect(slide, b, fill=BG_CANVAS, line=BORDER, line_pt=0.75)
            add_textbox(
                slide,
                Box(b.left + 0.08, b.top + 0.08, b.width - 0.16, 0.22),
                lbl,
                TextStyle(size=9.5, color=INK_500, align=PP_ALIGN.CENTER),
            )
            add_textbox(
                slide,
                Box(b.left + 0.08, b.top + 0.32, b.width - 0.16, 0.34),
                val,
                TextStyle(size=14, color=accent, bold=True, align=PP_ALIGN.CENTER),
            )

        prop_types = top_items_with_other(prop_dims.get("proposal_type"), max_bars=5, other_label="其他方案类型")
        add_textbox(
            slide,
            Box(rx + 0.22, panel_y + 1.58, 3.0, 0.24),
            "方案类型分布（Top 5）",
            TextStyle(size=11, color=INK_700, bold=True),
        )
        if prop_types:
            add_horizontal_bar_chart(
                slide, Box(rx + 0.18, panel_y + 1.86, half_w - 0.36, 2.60), prop_types, color=AMBER_600
            )
        opp = chips_line(prop_dims.get("opportunity_source"), limit=3)
        dept = chips_line(prop_dims.get("owner_dept"), limit=3)
        add_summary_strip(
            slide,
            Box(rx + 0.22, panel_y + 4.62, half_w - 0.44, 0.88),
            f"商机来源：{opp}\n负责部门：{dept}",
            accent=AMBER_600,
        )
    else:
        _add_empty_library_box(
            slide,
            Box(rx + 0.26, panel_y + 0.86, half_w - 0.52, panel_h - 1.12),
            title="方案库当前暂无已上传文档",
            desc="上传标书与售前方案并记录「方案类型 / 中标结果 / 商机来源」后，此处将自动展示中标率看板与分布图。",
        )
