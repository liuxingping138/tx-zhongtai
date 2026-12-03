"""只读列表、详情与按需正文。"""

from datetime import date, datetime

from anyio import to_thread
from platform_common.actors import Actor
from platform_common.errors import ApiError, ErrorCode, NotFoundError
from platform_common.excel import build_workbook_async

from app.core.audit import emit_content_audit, emit_export_audit
from app.core.config import get_settings
from app.core.source import Reader, Row, source_reader
from app.domain.fields import Kind, Status, export_columns
from app.domain.queries import ListQuery
from app.repositories import records


def serialize(row: Row) -> Row:
    result = dict(row)
    # 源库雪花 ID 超出 JS 安全整数范围，必须在 JSON 编码前转字符串。
    result["id"] = str(row["id"])
    for key, value in result.items():
        if isinstance(value, datetime):
            result[key] = value.isoformat(sep=" ")
        elif isinstance(value, date):
            result[key] = value.isoformat()
    return result


def list_records(kind: Kind, query: ListQuery) -> Row:
    with source_reader() as reader:
        rows = records.list_records(reader, kind, query)
    return {
        "items": [serialize(row) for row in rows[: query.page_size]],
        "has_more": len(rows) > query.page_size,
        "page": query.page,
        "page_size": query.page_size,
    }


def _locate(reader: Reader, kind: Kind, status: Status, record_id: int) -> tuple[Row | None, Status]:
    """先按指定状态找，找不到换另一个状态表；都没有再到原始表里不限状态找。

    「全部」视图列的是原始表（状态 0、1 都有），点其中状态 1 的行进详情会带 project_status=1：
    交付表的主键和原始表不是一套，按状态查两张表都对不上，只有不限状态查原始表才找得到。
    """

    order: list[Status] = [status, "0" if status == "1" else "1", "all"] if status in ("0", "1") else [status, "1"]
    for candidate in order:
        row = records.get_record(reader, kind, candidate, record_id)
        if row is not None:
            return row, candidate
    return None, status


def get_record(kind: Kind, status: Status, record_id: int) -> Row:
    with source_reader() as reader:
        row, _ = _locate(reader, kind, status, record_id)
    if row is None:
        raise NotFoundError("未找到该招中标记录，数据状态可能已变化")
    return serialize(row)


def _resolve_content_and_status(kind: Kind, status: Status, record_id: int) -> tuple[Row, Status]:
    with source_reader() as reader:
        row, resolved_status = _locate(reader, kind, status, record_id)
        if row is None:
            raise NotFoundError("未找到该招中标记录")
        row_status = str(row.get("project_status") or "").strip()
        effective_status: Status = "1" if row_status == "1" or (not row_status and resolved_status == "1") else "0"
        reference = None
        if resolved_status == "1":
            # 交付数据若本身有符合 QLM 规范的 content_id，可直接取用；否则反查原始表。
            # 从原始表（resolved_status 为 0/all）命中的行本身已带 collect_date，无需再反查一遍。
            content_id = str(row.get("project_content_id") or "").strip()
            if (
                content_id
                and len(content_id) <= records.QLM_ID_MAX_LENGTH
                and content_id.isascii()
                and content_id.isdecimal()
            ):
                reference = row
            elif content_id:
                reference = records.original_reference(reader, kind, row) or row
            else:
                reference = row
        else:
            reference = row
        content = records.read_content(reader, reference) if reference else None
    if not content:
        raise NotFoundError("未在指定正文表中找到该项目的正文记录")
    if not str(content.get("html") or "").strip():
        raise NotFoundError("已关联到源记录，但正文内容为空")
    return {"html": content["html"]}, effective_status


def get_content(kind: Kind, status: Status, record_id: int) -> Row:
    body, _ = _resolve_content_and_status(kind, status, record_id)
    return body


_DEFAULT_GET_CONTENT = get_content


async def view_content(kind: Kind, status: Status, record_id: int, *, actor: Actor) -> Row:
    """页面查看正文：读到了才记一条审计；审计写不进去抛 503，正文不返回。"""

    if get_content is _DEFAULT_GET_CONTENT:
        body, effective_status = await to_thread.run_sync(_resolve_content_and_status, kind, status, record_id)
    else:
        body = await to_thread.run_sync(get_content, kind, status, record_id)
        effective_status = status
    await emit_content_audit(actor=actor, kind=kind, record_id=record_id, project_status=effective_status)
    return body


def _read_export_rows(kind: Kind, query: ListQuery, limit: int) -> list[Row]:
    with source_reader() as reader:
        return records.export_records(reader, kind, query, limit=limit)


def _format_export_row(row: Row) -> Row:
    formatted = serialize(row)
    formatted["project_status"] = "通过" if str(row.get("project_status")) == "1" else "未通过"
    formatted["is_supp_scene"] = "已补充" if str(row.get("is_supp_scene")) == "1" else "未补充"
    return formatted


async def export_records(kind: Kind, query: ListQuery, *, actor: Actor | None = None) -> bytes:
    limit = get_settings().export_max_rows
    rows = await to_thread.run_sync(_read_export_rows, kind, query, limit)
    if len(rows) > limit:
        raise ApiError(
            f"当前筛选结果超过单次导出上限 {limit:,} 条，请先缩小筛选范围（如指定采集日期或省份）后再导出。",
            code=ErrorCode.VALIDATION_ERROR,
            http_status=422,
        )
    sheet_name = "中标基础数据" if kind == "winbid" else "招标基础数据"
    payload = await build_workbook_async(
        export_columns(kind),
        [_format_export_row(row) for row in rows],
        sheet_name=sheet_name,
        include_audit=False,
    )
    if actor is not None:
        await emit_export_audit(
            actor=actor,
            kind=kind,
            exported_rows=len(rows),
            filters=query.model_dump(mode="json", exclude_none=True),
        )
    return payload
