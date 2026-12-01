"""知识库只读与互动用例：列表查询、详情、预览、下载、收藏、单文件操作日志及范围鉴权审计。"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from platform_common.actors import Actor
from platform_common.errors import NotFoundError, PermissionDeniedError
from platform_common.filters import Filters
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.audit_emit import enqueue_event
from app.common.codebook_client import get_thinktank_dicts
from app.core import office_preview, storage
from app.core.config import get_settings
from app.knowledge.application.knowledge_out import log_out, to_out
from app.knowledge.application.knowledge_preview import (
    PDF_MEDIA_TYPE,
    FileStreamResult,
    etag_matches,
    expected_preview_etag,
    fallback_summary_bytes,
    is_pdf_file,
    not_modified_result,
    open_preview_pdf,
    open_storage_or_summary,
    single_chunk_stream,
)
from app.knowledge.domain.models import KnowledgeFile
from app.knowledge.domain.scopes import KnowledgeAccess
from app.knowledge.repositories import knowledge as repo


@dataclass(frozen=True)
class FileContentResult:
    content: bytes
    filename: str
    media_type: str


async def require_file(
    session: AsyncSession, file_id: uuid.UUID, *, lock: bool = False, key_share: bool = False
) -> KnowledgeFile:
    """`lock`：要改、删这一行；`key_share`：要插日志、收藏等指向它的外键行（见 repo.KEY_SHARE）。"""

    if lock:
        row = await repo.get_for_update(session, file_id)
    elif key_share:
        row = await repo.get_for_key_share(session, file_id)
    else:
        row = await repo.get_by_id(session, file_id)
    if row is None:
        raise NotFoundError("资料文件不存在")
    return row


async def audit_denial(
    session: AsyncSession,
    *,
    actor: Actor,
    row: KnowledgeFile,
    action: str,
    reason: str,
) -> None:
    await enqueue_event(
        session,
        event_type="thinktank.knowledge.access_denied",
        actor=actor,
        target_id=str(row.id),
        changes={
            "file_name": row.file_name,
            "file_type": row.file_type or "未定义",
            "industry_type": row.industry_type or "无",
            "attempted_action": action,
            "reason": reason,
        },
        extra={"outcome": "denied"},
    )
    # 拒绝时外层抛 403 会触发 get_db_session 回滚；提交当前事务留住越权审计。
    await session.commit()


async def assert_read(
    session: AsyncSession, actor: Actor, access: KnowledgeAccess, row: KnowledgeFile, action: str
) -> None:
    try:
        access.require_read(row.file_type, row.industry_type)
    except PermissionDeniedError as exc:
        await audit_denial(session, actor=actor, row=row, action=action, reason=str(exc))
        raise


async def assert_download(
    session: AsyncSession, actor: Actor, access: KnowledgeAccess, row: KnowledgeFile, action: str
) -> None:
    try:
        access.require_download(row.file_type, row.industry_type)
    except PermissionDeniedError as exc:
        await audit_denial(session, actor=actor, row=row, action=action, reason=str(exc))
        raise


async def assert_export(
    session: AsyncSession, actor: Actor, access: KnowledgeAccess, row: KnowledgeFile, action: str
) -> None:
    try:
        access.require_export(row.file_type, row.industry_type)
    except PermissionDeniedError as exc:
        await audit_denial(session, actor=actor, row=row, action=action, reason=str(exc))
        raise


async def list_knowledge(
    session: AsyncSession,
    *,
    actor: Actor,
    access: KnowledgeAccess,
    filters: Filters,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    rows, total = await repo.list_items(
        session,
        filters=filters,
        access=access,
        user_id=actor.id,
        page=page,
        page_size=page_size,
    )
    fav_ids = await repo.favorite_ids_for_user(session, user_id=actor.id, file_ids=[r.id for r in rows])
    return {
        "items": [to_out(row, is_favorited=row.id in fav_ids, access=access) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def get_options(session: AsyncSession, *, access: KnowledgeAccess) -> dict[str, Any]:
    dicts = await get_thinktank_dicts(get_settings())
    return await repo.list_options(session, access=access, dicts=dicts)


async def search_options(
    session: AsyncSession,
    *,
    field: str,
    keyword: str | None,
    access: KnowledgeAccess | None = None,
) -> list[str]:
    dicts = await get_thinktank_dicts(get_settings())
    return await repo.search_option_values(session, field=field, keyword=keyword, dicts=dicts, access=access)


async def get_detail(
    session: AsyncSession, *, actor: Actor, access: KnowledgeAccess, file_id: uuid.UUID
) -> dict[str, Any]:
    row = await require_file(session, file_id)
    await assert_read(session, actor, access, row, "read")
    fav = await repo.is_favorited(session, user_id=actor.id, file_id=row.id)
    return to_out(row, is_favorited=fav, access=access)


async def preview_knowledge(
    session: AsyncSession, *, actor: Actor, access: KnowledgeAccess, file_id: uuid.UUID
) -> dict[str, Any]:
    row = await require_file(session, file_id, key_share=True)
    await assert_read(session, actor, access, row, "preview")
    fav = await repo.is_favorited(session, user_id=actor.id, file_id=row.id)
    await repo.add_op_log(
        session,
        file_id=row.id,
        actor_id=actor.id,
        actor_name=actor.name,
        op_type="预览",
        detail=f"预览资料「{row.file_name}」",
    )
    await enqueue_event(
        session,
        event_type="thinktank.knowledge.previewed",
        actor=actor,
        target_id=str(row.id),
        changes={
            "file_name": row.file_name,
            "file_type": row.file_type or "未定义",
            "industry_type": row.industry_type or "无",
        },
    )
    ext = storage.effective_extension(row.file_name, row.file_suffix, row.storage_path)
    is_office_pdf = (
        office_preview.office_extension(row.file_name, row.file_suffix, row.storage_path) is not None
        and office_preview.has_libreoffice()
    )
    if row.storage_path and (ext == "PDF" or is_office_pdf):
        mode = "pdf"
    elif row.storage_path and ext in {"TXT", "MD", "CSV"}:
        mode = "text"
    else:
        mode = "summary"
    fallback_text = (
        f"资料名称：{row.file_name}\n文件类型：{row.file_type or '未定义'}\n行业类型：{row.industry_type or '无'}"
    )
    return {
        "item": to_out(row, is_favorited=fav, access=access),
        "preview": {
            "mode": mode,
            "has_binary": bool(row.storage_path),
            "content_text": row.content_text or fallback_text,
        },
    }


async def _record_download_audit(session: AsyncSession, actor: Actor, row: KnowledgeFile) -> None:
    await repo.add_op_log(
        session,
        file_id=row.id,
        actor_id=actor.id,
        actor_name=actor.name,
        op_type="下载",
        detail=f"下载资料「{row.file_name}」",
    )
    await enqueue_event(
        session,
        event_type="thinktank.knowledge.downloaded",
        actor=actor,
        target_id=str(row.id),
        changes={
            "file_name": row.file_name,
            "file_type": row.file_type or "未定义",
            "industry_type": row.industry_type or "无",
        },
    )


async def _audit_download_or_close(
    session: AsyncSession, actor: Actor, row: KnowledgeFile, stream: AsyncIterator[bytes]
) -> None:
    """记下载日志并提交；失败就关掉已打开的存储流再抛出。

    打开存储前交还过连接、锁已释放：记日志前重新拿 KEY SHARE，这会儿被删了回 404，不在插日志时撞外键回 500。
    """

    try:
        if await repo.get_for_key_share(session, row.id) is None:
            raise NotFoundError("资料文件不存在")
        await _record_download_audit(session, actor, row)
        await session.commit()
    except BaseException:
        await storage.close_stream(stream)
        raise


async def read_file_content(
    session: AsyncSession,
    *,
    actor: Actor,
    access: KnowledgeAccess,
    file_id: uuid.UUID,
    for_download: bool,
) -> FileContentResult:
    res = await stream_file_content(session, actor=actor, access=access, file_id=file_id, for_download=for_download)
    content = b"".join([chunk async for chunk in res.stream])
    return FileContentResult(content=content, filename=res.filename, media_type=res.media_type)


async def stream_file_content(
    session: AsyncSession,
    *,
    actor: Actor,
    access: KnowledgeAccess,
    file_id: uuid.UUID,
    for_download: bool,
    if_none_match: str | None = None,
) -> FileStreamResult:
    row = await require_file(session, file_id)
    if for_download:
        await assert_download(session, actor, access, row, "download")
    else:
        await assert_read(session, actor, access, row, "preview_content")
        candidate_etag = expected_preview_etag(row)
        if candidate_etag is not None and etag_matches(if_none_match, candidate_etag):
            return not_modified_result(row.file_name, candidate_etag)

    settings = get_settings()
    if not for_download and row.storage_path:
        office_ext = office_preview.office_extension(row.file_name, row.file_suffix, row.storage_path)
        if office_ext is not None or is_pdf_file(row):
            # 拉源文件、转码、压缩可能排队一两分钟：先交还数据库连接，否则几个人同时预览就占满连接池，全服务 503。
            await session.commit()
            pdf = await open_preview_pdf(settings, row, office_ext)
            if pdf is not None and etag_matches(if_none_match, pdf.etag):
                await storage.close_stream(pdf.stream)
                return not_modified_result(row.file_name, pdf.etag)
            if pdf is not None:
                return FileStreamResult(
                    stream=pdf.stream,
                    filename=pdf.filename,
                    media_type=PDF_MEDIA_TYPE,
                    content_length=pdf.size,
                    etag=pdf.etag,
                    ranged=True,
                )
        if office_ext is not None:
            raw = fallback_summary_bytes(row)
            return FileStreamResult(
                stream=single_chunk_stream(raw),
                filename=f"{row.file_name}.txt",
                media_type="text/plain; charset=utf-8",
                content_length=len(raw),
            )

    # 打开对象存储流（MinIO 网络 I/O）前先交还数据库连接，避免慢下载或存储抖动占住连接池。
    await session.commit()
    stream, filename, media_type, size, etag = await open_storage_or_summary(settings, row, for_download=for_download)
    if for_download:
        await _audit_download_or_close(session, actor, row, stream)
    return FileStreamResult(stream=stream, filename=filename, media_type=media_type, content_length=size, etag=etag)


async def close_file_stream(result: FileStreamResult) -> None:
    """响应结束（含客户端提前断开）后关掉对象存储的流，见 storage.MinioChunks。"""

    await storage.close_stream(result.stream)


async def toggle_favorite(
    session: AsyncSession,
    *,
    actor: Actor,
    access: KnowledgeAccess,
    file_id: uuid.UUID,
    favorite: bool,
) -> dict[str, Any]:
    row = await require_file(session, file_id, key_share=True)
    # 取消收藏只动自己的收藏行：范围被收回后也要能清掉，不然这些收藏一直留着、权限恢复时又冒出来
    if favorite:
        await assert_read(session, actor, access, row, "favorite")
    changed = await repo.set_favorite(session, user_id=actor.id, file_id=row.id, favorite=favorite)
    if changed:
        op_label = "收藏" if favorite else "取消收藏"
        event_type = "thinktank.knowledge.favorited" if favorite else "thinktank.knowledge.unfavorited"
        await repo.add_op_log(
            session,
            file_id=row.id,
            actor_id=actor.id,
            actor_name=actor.name,
            op_type=op_label,
            detail=f"{op_label}资料「{row.file_name}」",
        )
        await enqueue_event(
            session,
            event_type=event_type,
            actor=actor,
            target_id=str(row.id),
            changes={
                "file_name": row.file_name,
                "file_type": row.file_type or "未定义",
                "industry_type": row.industry_type or "无",
                "is_favorited": favorite,
            },
        )
    return {"id": str(row.id), "is_favorited": favorite}


async def list_logs(
    session: AsyncSession,
    *,
    actor: Actor,
    access: KnowledgeAccess,
    file_id: uuid.UUID,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    row = await require_file(session, file_id)
    await assert_read(session, actor, access, row, "logs")
    items, total = await repo.list_op_logs(session, file_id=row.id, page=page, page_size=page_size)
    return {"items": [log_out(item) for item in items], "total": total, "page": page, "page_size": page_size}
