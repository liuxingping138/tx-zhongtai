"""Excel 解压、行列和并发上限。"""

from __future__ import annotations

import asyncio
import io
import zipfile

import pytest
from defusedxml import EntitiesForbidden
from openpyxl import Workbook

from platform_common.columns import ColumnSpec
from platform_common.errors import ApiError
from platform_common.excel import _parse_limiter, parse_sheet, parse_sheet_async

_COLUMNS = (ColumnSpec("site_name", "网站名称"),)


def _sheet(rows: int) -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["网站名称"])
    for index in range(rows):
        sheet.append([f"站点{index}"])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_row_limit_rejects_extra_data_row() -> None:
    with pytest.raises(ApiError, match="行数超过上限"):
        parse_sheet(_sheet(3), _COLUMNS, max_rows=2)


def test_uncompressed_bytes_are_rejected() -> None:
    with pytest.raises(ApiError, match="解压后过大"):
        parse_sheet(_sheet(1), _COLUMNS, max_uncompressed_bytes=32)


def test_parse_concurrency_is_two() -> None:
    assert _parse_limiter.total_tokens == 2


def test_async_parse_still_returns_rows() -> None:
    rows = asyncio.run(parse_sheet_async(_sheet(1), _COLUMNS))
    assert rows[0]["site_name"] == "站点0"


def test_sparse_rows_rejected_before_iteration() -> None:
    book = Workbook()
    sheet = book.active
    sheet.append(["网站名称"])
    sheet.cell(100003, 1, "远处数据")
    buffer = io.BytesIO()
    book.save(buffer)
    with pytest.raises(ApiError, match="行数超过上限"):
        parse_sheet(buffer.getvalue(), _COLUMNS)


@pytest.mark.parametrize("dimension", [b'<dimension ref="A1:A1"/>', b""])
def test_false_or_missing_dimension_cannot_hide_wide_cells(dimension: bytes) -> None:
    import re
    import zipfile

    book = Workbook()
    sheet = book.active
    sheet.append(["网站名称"])
    sheet.cell(2, 129, "超宽")
    raw = io.BytesIO()
    book.save(raw)
    fixed = io.BytesIO()
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(fixed, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = re.sub(rb"<dimension[^>]*/>", dimension, data)
            dst.writestr(name, data)
    with pytest.raises(ApiError, match="列数超过上限"):
        parse_sheet(fixed.getvalue(), _COLUMNS)


@pytest.mark.asyncio
async def test_resolve_and_import_share_actual_concurrency_budget() -> None:
    import threading
    import time

    from platform_common.excel import run_excel_parse

    lock = threading.Lock()
    running = peak = 0

    def work() -> None:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.02)
        with lock:
            running -= 1

    await asyncio.gather(*(run_excel_parse(work) for _ in range(6)))
    assert peak == 2


def _with_entity_bomb(content: bytes) -> bytes:
    """把工作表 XML 换成带实体定义的版本：标准库解析器会展开实体，defusedxml 必须拒绝。"""
    source = zipfile.ZipFile(io.BytesIO(content))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                bomb = b'<!DOCTYPE worksheet [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
                assert b"<!DOCTYPE" not in data
                data = bomb + data
            target.writestr(info, data)
    return out.getvalue()


def test_entity_definitions_in_uploaded_xml_are_rejected() -> None:
    with pytest.raises(ApiError, match="无法读取 Excel 文件") as caught:
        parse_sheet(_with_entity_bomb(_sheet(1)), _COLUMNS)
    assert isinstance(caught.value.__cause__, EntitiesForbidden)


def test_preamble_prefixed_zip_bomb_cannot_bypass_uncompressed_limit() -> None:
    prefixed = b"X" + _sheet(1)
    with pytest.raises(ApiError, match="解压后过大"):
        parse_sheet(prefixed, _COLUMNS, max_uncompressed_bytes=32)


def test_non_zip_payload_returns_clean_422() -> None:
    with pytest.raises(ApiError, match="无法读取 Excel 文件") as caught:
        parse_sheet(b"not-an-excel-file", _COLUMNS)
    assert caught.value.http_status == 422


def test_full_sheet_dimension_tag_on_small_workbook_is_not_rejected() -> None:
    import re

    raw = _sheet(2)
    patched = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(patched, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = re.sub(rb"<dimension[^>]*/>", b'<dimension ref="A1:XFD1048576"/>', data)
            dst.writestr(name, data)
    rows = parse_sheet(patched.getvalue(), _COLUMNS)
    assert [row["site_name"] for row in rows] == ["站点0", "站点1"]


def _two_sheets(first_rows: int, second_rows: int) -> bytes:
    book = Workbook()
    first = book.active
    assert first is not None
    first.append(["网站名称"])
    for index in range(first_rows):
        first.append([f"站点{index}"])
    notes = book.create_sheet("说明")
    for index in range(second_rows):
        notes.append([f"说明{index}"])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_rows_on_sheets_that_are_not_read_do_not_count() -> None:
    """只读第一张表：原来所有工作表都按上限拦，带一张长说明页的导入表整份被挡回去。"""

    rows = parse_sheet(_two_sheets(2, 30), _COLUMNS, max_rows=20)
    assert [row["site_name"] for row in rows] == ["站点0", "站点1"]


def test_first_sheet_is_found_through_workbook_relationships() -> None:
    """第一张表不一定叫 sheet1.xml：按 workbook.xml 和它的 rels 找，大表换了文件名照样拦。"""

    raw = _two_sheets(30, 2)
    swapped = io.BytesIO()
    sheet1, sheet2 = "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"
    renames = {sheet1: sheet2, sheet2: sheet1}
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(swapped, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/_rels/workbook.xml.rels":
                data = data.replace(b"sheet1.xml", b"TMP").replace(b"sheet2.xml", b"sheet1.xml")
                data = data.replace(b"TMP", b"sheet2.xml")
            dst.writestr(renames.get(name, name), data)
    with pytest.raises(ApiError, match="行数超过上限"):
        parse_sheet(swapped.getvalue(), _COLUMNS, max_rows=20)


def test_first_sheet_outside_worksheets_dir_is_still_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """第一张表不在 xl/worksheets/ 目录下时 openpyxl 照样会读，坐标检查不能被路径过滤绕过。"""

    import platform_common.excel as excel_mod

    def fail_load(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("坐标检查应当在 load_workbook 之前拦截")

    monkeypatch.setattr(excel_mod, "load_workbook", fail_load)
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["网站名称"])
    sheet.cell(25, 1, "远处数据")
    raw = io.BytesIO()
    book.save(raw)
    moved = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw.getvalue())) as src, zipfile.ZipFile(moved, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/_rels/workbook.xml.rels":
                data = data.replace(b"/xl/worksheets/sheet1.xml", b"/xl/sheet1.xml").replace(
                    b"worksheets/sheet1.xml", b"sheet1.xml"
                )
            dst.writestr("xl/sheet1.xml" if name == "xl/worksheets/sheet1.xml" else name, data)
    with pytest.raises(ApiError, match="行数超过上限"):
        parse_sheet(moved.getvalue(), _COLUMNS, max_rows=20)


def _with_part(raw: bytes, name: str, data: bytes) -> bytes:
    patched = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(patched, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.namelist():
            dst.writestr(item, data if item == name else src.read(item))
    return patched.getvalue()


def test_sheet_check_does_not_keep_finished_elements() -> None:
    """只 clear() 不摘掉，清空的元素仍挂在父元素上：几十 KB 的 <a/> 序列能建出上千万个对象。"""

    import tracemalloc

    from platform_common.excel import _check_sheet_coordinates

    sheet = b"<worksheet>" + b"<a/>" * 300_000 + b"</worksheet>"
    tracemalloc.start()
    try:
        _check_sheet_coordinates(io.BytesIO(sheet), max_rows=10, max_columns=10)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    # 原来每个元素都留着，30 万个要二三十 MB；摘掉后只和嵌套深度有关。
    assert peak < 4 * 1024 * 1024


def test_too_many_elements_in_a_fully_parsed_part_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    from platform_common import xlsx_parts

    monkeypatch.setattr(xlsx_parts, "EXCEL_MAX_PART_ELEMENTS", 1_000)
    styles = b"<styleSheet>" + b"<a/>" * 2_000 + b"</styleSheet>"
    with pytest.raises(ApiError, match="内部结构过于复杂"):
        parse_sheet(_with_part(_sheet(1), "xl/styles.xml", styles), _COLUMNS)


def test_deeply_nested_xml_is_rejected() -> None:
    sheet = b"<worksheet>" + b"<a>" * 200 + b"</a>" * 200 + b"</worksheet>"
    with pytest.raises(ApiError, match="嵌套过深"):
        parse_sheet(_with_part(_sheet(1), "xl/worksheets/sheet1.xml", sheet), _COLUMNS)
