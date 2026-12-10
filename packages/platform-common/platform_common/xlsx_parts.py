"""在 xlsx 包里按关系找部件：上传文件不可信，XML 一律用 defusedxml 解析。"""

from __future__ import annotations

import posixpath
import zipfile
from collections.abc import Iterator
from typing import IO, TYPE_CHECKING

from defusedxml.ElementTree import fromstring as safe_fromstring
from defusedxml.ElementTree import iterparse as safe_iterparse

from platform_common.errors import ApiError, ErrorCode

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element

# 解压字节挡不住「小字节、多元素」：64MB 的 <a/> 有一千六百多万个元素，整树建出来要一两 GB。
# 工作表边读边丢；openpyxl 会整份读进来的其他部件（sharedStrings、styles、workbook、.rels）先数元素。
# 10 万行 × 几十列、大量不重复文本的共享字符串约一两百万个元素，500 万留足余量。
EXCEL_MAX_PART_ELEMENTS = 5_000_000
_MAX_XML_DEPTH = 64
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _rel_target(archive: zipfile.ZipFile, rels_path: str, base_dir: str, *, rel_id: str = "", kind: str = "") -> str:
    """按关系 ID 或类型后缀在 .rels 里找目标，返回包内路径（相对路径按所在目录展开）。"""

    for rel in safe_fromstring(archive.read(rels_path)):
        if (rel_id and rel.get("Id") == rel_id) or (kind and (rel.get("Type") or "").endswith(kind)):
            target = rel.get("Target") or ""
            if target.startswith("/"):
                return target.lstrip("/")
            return posixpath.normpath(posixpath.join(base_dir, target))
    raise KeyError(rel_id or kind)


def first_sheet_part(archive: zipfile.ZipFile) -> str | None:
    """openpyxl 读的第一张表（workbook.xml 里 <sheets> 的第一个）在包里的路径；解析不出来返回 None。"""

    try:
        workbook = _rel_target(archive, "_rels/.rels", "", kind="/officeDocument")
        directory, name = posixpath.split(workbook)
        sheets = next(child for child in safe_fromstring(archive.read(workbook)) if _local(child.tag) == "sheets")
        first = next(iter(sheets)).get(_REL_ID) or ""
        part = _rel_target(archive, posixpath.join(directory, "_rels", f"{name}.rels"), directory, rel_id=first)
    except Exception:  # noqa: BLE001  包结构不认识时退回检查全部工作表，不放松上限
        return None
    return part if part in archive.namelist() else None


def sheet_parts_to_check(archive: zipfile.ZipFile) -> list[str]:
    """只读第一张表就只检查它（哪怕路径不在 xl/worksheets/ 下）；定位不到时退回检查全部工作表。"""

    first = first_sheet_part(archive)
    if first is not None:
        return [first]
    return [name for name in archive.namelist() if name.startswith("xl/worksheets/") and name.endswith(".xml")]


def streamed_elements(source: IO[bytes], *, max_elements: int | None = None) -> Iterator[Element]:
    """逐个给出解析完的元素，给出后立即从父元素上摘掉：内存只和嵌套深度有关，不随元素个数增长。

    只 element.clear() 不够：清空的元素仍挂在父元素的子列表里，整棵树照样随解析增长。
    上传文件不可信，用 defusedxml 解析：禁止实体展开和外部实体。
    """

    stack: list[Element] = []
    count = 0
    for event, element in safe_iterparse(source, events=("start", "end")):
        if event == "start":
            count += 1
            if max_elements is not None and count > max_elements:
                raise ApiError("Excel 内部结构过于复杂", code=ErrorCode.VALIDATION_ERROR, http_status=422)
            if len(stack) >= _MAX_XML_DEPTH:
                raise ApiError("Excel 内部结构嵌套过深", code=ErrorCode.VALIDATION_ERROR, http_status=422)
            stack.append(element)
            continue
        stack.pop()
        yield element
        element.clear()
        if stack:
            stack[-1].remove(element)


def check_part_elements(archive: zipfile.ZipFile, *, max_elements: int | None = None) -> None:
    """openpyxl 和定位首表时会整份解析的部件（工作表以外的 XML / .rels），先流式数一遍元素个数。"""

    limit = EXCEL_MAX_PART_ELEMENTS if max_elements is None else max_elements
    for name in archive.namelist():
        if name.startswith("xl/worksheets/") or not name.endswith((".xml", ".rels")):
            continue
        with archive.open(name) as source:
            for _ in streamed_elements(source, max_elements=limit):
                pass
