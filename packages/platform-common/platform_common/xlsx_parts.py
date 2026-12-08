"""在 xlsx 包里按关系找部件：上传文件不可信，XML 一律用 defusedxml 解析。"""

from __future__ import annotations

import posixpath
import zipfile

from defusedxml.ElementTree import fromstring as safe_fromstring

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
