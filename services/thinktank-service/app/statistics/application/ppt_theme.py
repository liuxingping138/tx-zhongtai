"""智库统计汇报 PPT 的 16:9 版式基座、品牌色板与基础图形/表格组件。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.presentation import Presentation as PresentationObj
from pptx.slide import Slide
from pptx.table import _Cell
from pptx.util import Inches, Pt

SLIDE_W = 13.333
SLIDE_H = 7.5
MARGIN_X = 0.46
CONTENT_W = SLIDE_W - MARGIN_X * 2
FONT_NAME = "Microsoft YaHei"


def _rgb(r: int, g: int, b: int) -> RGBColor:
    return cast(RGBColor, cast(Any, RGBColor)(r, g, b))


BLUE_700 = _rgb(0x1E, 0x42, 0x9F)
BLUE_600 = _rgb(0x33, 0x55, 0xDD)
BLUE_50 = _rgb(0xF5, 0xF7, 0xFF)
BLUE_BORDER = _rgb(0xDB, 0xE4, 0xFF)

TEAL_700 = _rgb(0x0F, 0x76, 0x6E)
TEAL_50 = _rgb(0xE6, 0xF7, 0xF5)
TEAL_BORDER = _rgb(0xBF, 0xE6, 0xE1)

AMBER_600 = _rgb(0xD9, 0x82, 0x2B)
AMBER_700 = _rgb(0x94, 0x53, 0x12)
AMBER_50 = _rgb(0xFE, 0xF6, 0xEB)
AMBER_BORDER = _rgb(0xF3, 0xD7, 0xB0)

GREEN_600 = _rgb(0x2D, 0xA4, 0x71)
GREEN_700 = _rgb(0x1F, 0x78, 0x52)
GREEN_50 = _rgb(0xEA, 0xFA, 0xF2)

INK_900 = _rgb(0x0F, 0x17, 0x2A)
INK_700 = _rgb(0x33, 0x41, 0x55)
INK_500 = _rgb(0x64, 0x74, 0x8B)
INK_400 = _rgb(0x94, 0xA3, 0xB8)

BORDER = _rgb(0xE2, 0xE8, 0xF0)
BORDER_STRONG = _rgb(0xCB, 0xD5, 0xE1)
TABLE_HEAD = _rgb(0xF1, 0xF5, 0xF9)
BG_CANVAS = _rgb(0xF8, 0xFA, 0xFC)
WHITE = _rgb(0xFF, 0xFF, 0xFF)


@dataclass(frozen=True, slots=True)
class Box:
    left: float
    top: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class TextStyle:
    size: float = 11.0
    color: RGBColor = INK_900
    bold: bool = False
    align: PP_ALIGN = PP_ALIGN.LEFT
    anchor: MSO_ANCHOR = MSO_ANCHOR.TOP


def new_presentation() -> PresentationObj:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    return prs


def add_rect(
    slide: Slide,
    box: Box,
    *,
    fill: RGBColor | None = WHITE,
    line: RGBColor | None = None,
    line_pt: float = 0.75,
) -> object:
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(box.left),
        Inches(box.top),
        Inches(box.width),
        Inches(box.height),
    )
    if fill is not None:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
    else:
        shape.fill.background()
    if line is not None:
        shape.line.color.rgb = line
        shape.line.width = Pt(line_pt)
    else:
        shape.line.fill.background()
    return shape


def add_textbox(slide: Slide, box: Box, text: str, style: TextStyle | None = None) -> None:
    st = style or TextStyle()
    tb = slide.shapes.add_textbox(Inches(box.left), Inches(box.top), Inches(box.width), Inches(box.height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = st.anchor
    tf.margin_left = Pt(2)
    tf.margin_right = Pt(2)
    tf.margin_top = Pt(1)
    tf.margin_bottom = Pt(1)
    lines = text.split("\n")
    for idx, line in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = st.align
        run = p.add_run()
        run.text = line
        run.font.name = FONT_NAME
        run.font.size = Pt(st.size)
        run.font.bold = st.bold
        run.font.color.rgb = st.color


def add_slide_chrome(
    prs: PresentationObj,
    *,
    kicker: str,
    title: str,
    meta_pill: str,
    page_num: int,
    total_pages: int = 5,
) -> Slide:
    """创建标准 16:9 内页骨架：顶部蓝色细条、白底标题栏、浅灰画布、底部页码栏。"""

    slide: Slide = cast(Any, prs.slides).add_slide(prs.slide_layouts[6])
    add_rect(slide, Box(0, 0, SLIDE_W, SLIDE_H), fill=BG_CANVAS)
    add_rect(slide, Box(0, 0, SLIDE_W, 1.05), fill=WHITE)
    add_rect(slide, Box(0, 0, SLIDE_W, 0.055), fill=BLUE_600)
    add_rect(slide, Box(0, 1.045, SLIDE_W, 0.012), fill=BORDER)

    add_textbox(
        slide,
        Box(MARGIN_X, 0.14, 9.2, 0.24),
        kicker,
        TextStyle(size=10, color=BLUE_600, bold=True),
    )
    add_textbox(
        slide,
        Box(MARGIN_X, 0.39, 9.4, 0.56),
        title,
        TextStyle(size=16.5, color=INK_900, bold=True, anchor=MSO_ANCHOR.MIDDLE),
    )

    pill_w = 2.95
    pill_box = Box(SLIDE_W - MARGIN_X - pill_w, 0.32, pill_w, 0.40)
    add_rect(slide, pill_box, fill=BLUE_50, line=BLUE_BORDER, line_pt=0.75)
    add_textbox(
        slide,
        pill_box,
        meta_pill,
        TextStyle(size=10, color=BLUE_700, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE),
    )

    add_rect(slide, Box(0, SLIDE_H - 0.38, SLIDE_W, 0.38), fill=WHITE)
    add_rect(slide, Box(0, SLIDE_H - 0.38, SLIDE_W, 0.012), fill=BORDER)
    add_textbox(
        slide,
        Box(MARGIN_X, SLIDE_H - 0.33, 6.0, 0.28),
        "鲲宇数智 · 智库资产与运营统计简报",
        TextStyle(size=9.5, color=INK_400, anchor=MSO_ANCHOR.MIDDLE),
    )
    add_textbox(
        slide,
        Box(SLIDE_W - MARGIN_X - 1.5, SLIDE_H - 0.33, 1.5, 0.28),
        f"0{page_num} / 0{total_pages}",
        TextStyle(size=9.5, color=INK_500, bold=True, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE),
    )
    return slide


def add_card(
    slide: Slide,
    box: Box,
    *,
    title: str,
    subtitle: str = "",
    accent: RGBColor = BLUE_600,
) -> None:
    add_rect(slide, box, fill=WHITE, line=BORDER, line_pt=0.75)
    add_rect(slide, Box(box.left + 0.18, box.top + 0.19, 0.055, 0.20), fill=accent)
    add_textbox(
        slide,
        Box(box.left + 0.30, box.top + 0.14, box.width - 2.6, 0.30),
        title,
        TextStyle(size=12.5, color=INK_900, bold=True, anchor=MSO_ANCHOR.MIDDLE),
    )
    if subtitle:
        add_textbox(
            slide,
            Box(box.left + box.width - 2.9, box.top + 0.14, 2.72, 0.30),
            subtitle,
            TextStyle(size=9.5, color=INK_500, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE),
        )


def add_kpi_card(
    slide: Slide,
    box: Box,
    *,
    label: str,
    value: str,
    sub: str,
    accent: RGBColor = BLUE_600,
) -> None:
    add_rect(slide, box, fill=WHITE, line=BORDER, line_pt=0.75)
    add_rect(slide, Box(box.left, box.top, box.width, 0.05), fill=accent)
    add_textbox(
        slide, Box(box.left + 0.14, box.top + 0.12, box.width - 0.28, 0.22), label, TextStyle(size=10, color=INK_500)
    )
    add_textbox(
        slide,
        Box(box.left + 0.14, box.top + 0.36, box.width - 0.28, 0.42),
        value,
        TextStyle(size=22, color=INK_900, bold=True, anchor=MSO_ANCHOR.MIDDLE),
    )
    add_textbox(
        slide, Box(box.left + 0.14, box.top + 0.80, box.width - 0.28, 0.24), sub, TextStyle(size=9.5, color=INK_500)
    )


def add_summary_strip(slide: Slide, box: Box, text: str, *, accent: RGBColor = BLUE_600) -> None:
    add_rect(slide, box, fill=BG_CANVAS, line=BORDER, line_pt=0.75)
    add_rect(slide, Box(box.left, box.top, 0.05, box.height), fill=accent)
    add_textbox(
        slide,
        Box(box.left + 0.14, box.top + 0.04, box.width - 0.24, box.height - 0.08),
        text,
        TextStyle(size=9.5, color=INK_700, anchor=MSO_ANCHOR.MIDDLE),
    )


def format_cell(
    cell: object,
    text: str,
    *,
    style: TextStyle,
    fill: RGBColor | None = None,
) -> None:
    if not isinstance(cell, _Cell):
        return
    if fill is not None:
        cast(Any, cell.fill).solid()
        cell.fill.fore_color.rgb = fill
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    cell.margin_left = Pt(6)
    cell.margin_right = Pt(6)
    cell.margin_top = Pt(3)
    cell.margin_bottom = Pt(3)
    tf = cell.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = style.align
    run = p.add_run()
    run.text = text
    run.font.name = FONT_NAME
    run.font.size = Pt(style.size)
    run.font.bold = style.bold
    run.font.color.rgb = style.color
