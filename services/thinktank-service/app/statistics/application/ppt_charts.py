"""智库统计汇报 PPT 原生图表组件（圆环图、水平条形图、堆叠柱状图、折线图）。"""

from __future__ import annotations

from typing import Any, cast

from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.slide import Slide
from pptx.util import Inches, Pt

from app.statistics.application.ppt_theme import (
    AMBER_600,
    BLUE_600,
    BORDER,
    FONT_NAME,
    INK_500,
    INK_700,
    INK_900,
    TEAL_700,
    WHITE,
    Box,
)


def _new_chart_data() -> Any:
    return cast(Any, CategoryChartData)()


def chart_label(name: object) -> str:
    """图表类目名写进 PPT 内嵌的 xlsx 前先防公式。

    python-pptx 经 xlsxwriter 写图表数据，`=` 开头的字符串存成公式、`{=…}` 存成数组公式；
    类型名来自码表和上传标签，在 PowerPoint 里点「编辑数据」就成了活公式。
    前面加一个零宽空格：图上看不出来，表格里也只是文本。
    """

    text = str(name)
    if text.startswith(("=", "{")):
        return "\u200b" + text
    return text


def _add_chart(slide: Slide, chart_type: XL_CHART_TYPE, box: Box, data: Any) -> Any:
    frame = cast(Any, slide.shapes).add_chart(
        chart_type,
        Inches(box.left),
        Inches(box.top),
        Inches(box.width),
        Inches(box.height),
        data,
    )
    return frame.chart


def _style_axis_labels(axis: Any, *, size: float = 9.5, color: RGBColor = INK_500) -> None:
    axis.tick_labels.font.name = FONT_NAME
    axis.tick_labels.font.size = Pt(size)
    axis.tick_labels.font.color.rgb = color


def add_donut_chart(
    slide: Slide,
    box: Box,
    slices: list[tuple[str, int, RGBColor]],
) -> None:
    """三库占比原生圆环图；各切片均关闭图例与内置标签，由右侧自定义图例与中心总数文本配合展示。"""

    non_empty = [(name, val, color) for name, val, color in slices if val > 0]
    if not non_empty:
        non_empty = [("暂无数据", 1, BORDER)]

    chart_data = _new_chart_data()
    chart_data.categories = [chart_label(name) for name, _, _ in non_empty]
    chart_data.add_series("占比", [val for _, val, _ in non_empty])

    chart = _add_chart(slide, XL_CHART_TYPE.DOUGHNUT, box, chart_data)
    chart.has_legend = False
    chart.has_title = False
    plot = chart.plots[0]
    plot.has_data_labels = False
    series = plot.series[0]
    for idx, (_, _, color) in enumerate(non_empty):
        point = series.points[idx]
        point.format.fill.solid()
        point.format.fill.fore_color.rgb = color
        point.format.line.color.rgb = WHITE
        point.format.line.width = Pt(1.5)


def add_horizontal_bar_chart(
    slide: Slide,
    box: Box,
    items: list[tuple[str, int]],
    *,
    color: RGBColor = BLUE_600,
) -> None:
    """分类分布原生水平条形图：第一名在最上方，右侧直接标出数值，隐藏冗余坐标轴网格。"""

    chart_data = _new_chart_data()
    chart_data.categories = [chart_label(name) for name, _ in items]
    chart_data.add_series("数量", [val for _, val in items])

    chart = _add_chart(slide, XL_CHART_TYPE.BAR_CLUSTERED, box, chart_data)
    chart.has_legend = False
    chart.has_title = False

    plot = chart.plots[0]
    plot.gap_width = 75
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.position = XL_LABEL_POSITION.OUTSIDE_END
    labels.font.name = FONT_NAME
    labels.font.size = Pt(9.5)
    labels.font.bold = True
    labels.font.color.rgb = INK_900

    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = color

    cat_axis = chart.category_axis
    cat_axis.reverse_order = True
    cat_axis.has_major_gridlines = False
    cat_axis.format.line.color.rgb = BORDER
    _style_axis_labels(cat_axis, size=10, color=INK_700)

    val_axis = chart.value_axis
    val_axis.visible = False
    val_axis.has_major_gridlines = False


def add_stacked_column_chart(slide: Slide, box: Box, trend: list[dict[str, Any]]) -> None:
    """周期分库新增上传原生堆叠柱状图。"""

    chart_data = _new_chart_data()
    chart_data.categories = [chart_label(p["label"]) for p in trend]
    chart_data.add_series("资料库", [int(p["knowledge_uploads"]) for p in trend])
    chart_data.add_series("报告库", [int(p["reports_uploads"]) for p in trend])
    chart_data.add_series("方案库", [int(p["proposals_uploads"]) for p in trend])

    chart = _add_chart(slide, XL_CHART_TYPE.COLUMN_STACKED, box, chart_data)
    chart.has_title = False
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False
    chart.legend.font.name = FONT_NAME
    chart.legend.font.size = Pt(9.5)
    chart.legend.font.color.rgb = INK_700

    plot = chart.plots[0]
    plot.gap_width = 90
    colors = (BLUE_600, TEAL_700, AMBER_600)
    for series, color in zip(plot.series, colors, strict=True):
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = color

    cat_axis = chart.category_axis
    cat_axis.has_major_gridlines = False
    cat_axis.format.line.color.rgb = BORDER
    _style_axis_labels(cat_axis, size=9, color=INK_500)

    val_axis = chart.value_axis
    val_axis.has_major_gridlines = True
    val_axis.major_gridlines.format.line.color.rgb = BORDER
    val_axis.format.line.fill.background()
    _style_axis_labels(val_axis, size=9, color=INK_500)


def add_trend_line_chart(slide: Slide, box: Box, trend: list[dict[str, Any]]) -> None:
    """周期在线预览、原文件下载与标签维护原生折线图。"""

    chart_data = _new_chart_data()
    chart_data.categories = [str(p["label"]) for p in trend]
    chart_data.add_series("在线预览", [int(p["previews"]) for p in trend])
    chart_data.add_series("原文件下载", [int(p["downloads"]) for p in trend])
    chart_data.add_series("标签维护", [int(p["governance"]) for p in trend])

    chart = _add_chart(slide, XL_CHART_TYPE.LINE_MARKERS, box, chart_data)
    chart.has_title = False
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False
    chart.legend.font.name = FONT_NAME
    chart.legend.font.size = Pt(9.5)
    chart.legend.font.color.rgb = INK_700

    colors = (BLUE_600, TEAL_700, AMBER_600)
    for series, color in zip(chart.plots[0].series, colors, strict=True):
        series.smooth = False
        series.format.line.color.rgb = color
        series.format.line.width = Pt(2.25)
        series.marker.size = 6
        series.marker.format.fill.solid()
        series.marker.format.fill.fore_color.rgb = color
        series.marker.format.line.color.rgb = WHITE

    cat_axis = chart.category_axis
    cat_axis.has_major_gridlines = False
    cat_axis.format.line.color.rgb = BORDER
    _style_axis_labels(cat_axis, size=9, color=INK_500)

    val_axis = chart.value_axis
    val_axis.has_major_gridlines = True
    val_axis.major_gridlines.format.line.color.rgb = BORDER
    val_axis.format.line.fill.background()
    _style_axis_labels(val_axis, size=9, color=INK_500)
