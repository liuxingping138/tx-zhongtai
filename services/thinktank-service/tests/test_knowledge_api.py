"""知识库核心用例与路由端到端测试：列表、预览、收藏、下载、导出、导出未定义、上传、打标、编辑、删除与审计。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from platform_common.actors import Actor
from platform_common.errors import ApiError, NotFoundError, PermissionDeniedError, VersionConflictError
from platform_common.route_audit import iter_api_routes

from app.common import storage_cleanup
from app.core import preview_cache
from app.core.database import get_db_session
from app.knowledge.api import routes as knowledge_routes
from app.knowledge.application import export_import, knowledge, knowledge_preview, knowledge_write
from app.knowledge.domain.models import KnowledgeFile, KnowledgeOpLog
from app.knowledge.domain.scopes import FULL_ACCESS, KnowledgeAccess
from app.main import app
from tests.helpers import no_pdf_tools, preview_settings

ACTOR = Actor(id="u1", name="测试管理员")
NOW = datetime(2026, 11, 18, 8, 0, tzinfo=UTC)


class _Session:
    def __init__(self) -> None:
        self.added: list[Any] = []
        self.deleted: list[Any] = []
        self.flush = AsyncMock()
        self.commit = AsyncMock()

    def add(self, row: Any) -> None:
        self.added.append(row)

    async def delete(self, row: Any) -> None:
        self.deleted.append(row)


def _sample_file(**overrides: Any) -> KnowledgeFile:
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "file_name": "专线产品培训手册-2026.pdf",
        "file_type": "产品",
        "operator_type": "电信",
        "depart_affiliation": "政企专班",
        "industry_type": "无",
        "app_scenario": "无",
        "market_category": "行客",
        "product_type": "网",
        "product_sub_type": "智算专线",
        "prov_name": "集团",
        "data_time": "2026/6",
        "uploaded_at": NOW,
        "file_suffix": "PDF",
        "file_size_bytes": 2048,
        "storage_path": "",
        "content_text": "测试文档正文摘要",
        "remark": "",
        "is_defined": True,
        "version": 1,
        "created_at": NOW,
        "created_by_id": "seed",
        "created_by_name": "系统初始化",
        "updated_at": NOW,
        "updated_by_id": "seed",
        "updated_by_name": "系统初始化",
    }
    defaults.update(overrides)
    return KnowledgeFile(**defaults)


def _parsed(rows: list[dict[str, str]]) -> AsyncMock:
    """替身：表头就是这些行里出现过的字段。"""

    present = frozenset(field for row in rows for field in row)
    return AsyncMock(return_value=(rows, present))


def _hook_events(monkeypatch: pytest.MonkeyPatch, *modules: Any) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    async def _capture(_session: Any, **kwargs: Any) -> None:
        events.append(kwargs)

    for mod in modules:
        monkeypatch.setattr(mod, "enqueue_event", _capture)
    return events


async def test_preview_favorite_download_logs_and_audit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    row = _sample_file(storage_path="knowledge/doc.pdf")
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge/doc.pdf").write_bytes(b"%PDF-1.4 sample")
    monkeypatch.setenv("THINKTANK_STORAGE_DIR", str(tmp_path))
    from app.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(knowledge, "get_settings", lambda: preview_settings(tmp_path))
    no_pdf_tools(monkeypatch)

    op_logs: list[dict[str, Any]] = []
    events = _hook_events(monkeypatch, knowledge)
    monkeypatch.setattr(knowledge.repo, "get_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "is_favorited", AsyncMock(return_value=False))
    monkeypatch.setattr(knowledge.repo, "set_favorite", AsyncMock(return_value=True))
    monkeypatch.setattr(
        knowledge.repo,
        "add_op_log",
        AsyncMock(side_effect=lambda _s, **kw: op_logs.append(kw)),
    )
    monkeypatch.setattr(
        knowledge.repo,
        "list_op_logs",
        AsyncMock(
            return_value=(
                [
                    KnowledgeOpLog(
                        id=uuid.uuid4(),
                        file_id=row.id,
                        actor_id="u1",
                        actor_name="测试管理员",
                        op_type="预览",
                        detail="预览资料",
                        created_at=NOW,
                    )
                ],
                1,
            )
        ),
    )

    session = _Session()
    preview_res = await knowledge.preview_knowledge(session, actor=ACTOR, access=FULL_ACCESS, file_id=row.id)  # type: ignore[arg-type]
    assert preview_res["preview"]["mode"] == "pdf"
    assert preview_res["preview"]["has_binary"] is True

    fav_res = await knowledge.toggle_favorite(session, actor=ACTOR, access=FULL_ACCESS, file_id=row.id, favorite=True)  # type: ignore[arg-type]
    assert fav_res == {"id": str(row.id), "is_favorited": True}

    dl_res = await knowledge.read_file_content(
        session,
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        for_download=True,  # type: ignore[arg-type]
    )
    assert dl_res.content == b"%PDF-1.4 sample"
    assert dl_res.filename == row.file_name

    # 内容预览不重复记下载日志
    inline_res = await knowledge.read_file_content(
        session,
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        for_download=False,  # type: ignore[arg-type]
    )
    assert inline_res.content == b"%PDF-1.4 sample"

    logs_res = await knowledge.list_logs(session, actor=ACTOR, access=FULL_ACCESS, file_id=row.id, page=1, page_size=10)  # type: ignore[arg-type]
    assert logs_res["total"] == 1
    assert [op["op_type"] for op in op_logs] == ["预览", "收藏", "下载"]
    assert [ev["event_type"] for ev in events] == [
        "thinktank.knowledge.previewed",
        "thinktank.knowledge.favorited",
        "thinktank.knowledge.downloaded",
    ]


async def test_access_denied_records_audit_and_commits(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _sample_file(file_type="产品", industry_type="金融")
    events = _hook_events(monkeypatch, knowledge)
    monkeypatch.setattr(knowledge.repo, "get_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_for_update", AsyncMock(return_value=row))

    export_only = KnowledgeAccess.from_levels(
        {"thinktank.file_type.product": "EXPORT", "thinktank.industry_type.finance": "EXPORT"}
    )
    session = _Session()

    # 仅有 EXPORT 权限但未开通独立下载权时不能下载
    with pytest.raises(PermissionDeniedError, match="文件下载权限"):
        await knowledge.read_file_content(session, actor=ACTOR, access=export_only, file_id=row.id, for_download=True)  # type: ignore[arg-type]
    assert events[-1]["event_type"] == "thinktank.knowledge.access_denied"
    assert events[-1]["extra"] == {"outcome": "denied"}
    assert session.commit.await_count == 1

    # 无行业权限不能预览
    no_fin = KnowledgeAccess.from_levels({"thinktank.file_type.product": "FULL", "thinktank.industry_type.edu": "FULL"})
    with pytest.raises(PermissionDeniedError):
        await knowledge.preview_knowledge(session, actor=ACTOR, access=no_fin, file_id=row.id)  # type: ignore[arg-type]
    assert len(events) == 2

    # 不能将资料编辑移动到超出自身授权范围的行业
    with pytest.raises(PermissionDeniedError):
        await knowledge_write.update_metadata(
            session,  # type: ignore[arg-type]
            actor=ACTOR,
            access=KnowledgeAccess.from_levels(
                {"thinktank.file_type.product": "FULL", "thinktank.industry_type.finance": "FULL"}
            ),
            file_id=row.id,
            data={"version": 1, "industry_type": "军工|教育" if False else "教育"},
        )


async def test_upload_update_and_delete_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(knowledge_write, "get_settings", lambda: SimpleNamespace(storage_dir=str(tmp_path)))
    events = _hook_events(monkeypatch, knowledge_write)
    op_logs: list[dict[str, Any]] = []
    monkeypatch.setattr(knowledge_write.repo, "add_op_log", AsyncMock(side_effect=lambda _s, **kw: op_logs.append(kw)))
    monkeypatch.setattr(knowledge_write.repo, "is_favorited", AsyncMock(return_value=False))

    session = _Session()
    created = await knowledge_write.upload_knowledge_file(
        session,  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        filename="行业方案.pdf",
        content=b"%PDF-1.7",
        metadata={"file_type": "产品", "industry_type": "教育", "market_category": "行客"},
    )
    assert created["file_name"] == "行业方案.pdf"
    assert created["is_defined"] is True
    assert events[-1]["event_type"] == "thinktank.knowledge.created"

    # 不支持扩展名拒收
    with pytest.raises(ApiError, match="仅支持"):
        await knowledge_write.upload_knowledge_file(
            session,  # type: ignore[arg-type]
            actor=ACTOR,
            access=FULL_ACCESS,
            filename="script.exe",
            content=b"bad",
            metadata={},
        )

    # 乐观锁冲突与枚举校验
    stored_row: KnowledgeFile = session.added[0]
    monkeypatch.setattr(knowledge_write.repo, "get_for_update", AsyncMock(return_value=stored_row))
    with pytest.raises(VersionConflictError):
        await knowledge_write.update_metadata(
            session,
            actor=ACTOR,
            access=FULL_ACCESS,
            file_id=stored_row.id,
            data={"version": 9},  # type: ignore[arg-type]
        )
    with pytest.raises(ApiError, match="不支持的运营商类型"):
        await knowledge_write.update_metadata(
            session,  # type: ignore[arg-type]
            actor=ACTOR,
            access=FULL_ACCESS,
            file_id=stored_row.id,
            data={"version": 1, "operator_type": "非法运营商"},
        )

    updated = await knowledge_write.update_metadata(
        session,  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=stored_row.id,
        data={"version": 1, "industry_type": "中小|教育", "product_type": "云|网"},
    )
    assert updated["version"] == 2
    assert updated["industry_type"] == "中小|教育"
    assert events[-1]["event_type"] == "thinktank.knowledge.updated"

    # 删文件时连它的 Office 预览缓存一起删，删掉的资料不留在磁盘上
    cache_dir = tmp_path / "preview_cache"
    key = preview_cache.cache_key_for(str(stored_row.id), stored_row.storage_path, stored_row.file_size_bytes)
    await asyncio.to_thread(cache_dir.mkdir)
    await asyncio.to_thread((cache_dir / f"{key}.pdf").write_bytes, b"%PDF")
    deleted = await knowledge_write.delete_knowledge_file(
        session,
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=stored_row.id,  # type: ignore[arg-type]
    )
    assert deleted == {"deleted": True}
    assert events[-1]["event_type"] == "thinktank.knowledge.deleted"
    assert not await asyncio.to_thread((cache_dir / f"{key}.pdf").exists)


async def test_export_undefined_and_upload_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    undef_row = _sample_file(file_name="未分类调研.pdf", file_type="", is_defined=False)
    events = _hook_events(monkeypatch, export_import)
    monkeypatch.setattr(export_import.repo, "count_undefined", AsyncMock(return_value=1))
    monkeypatch.setattr(export_import.repo, "list_undefined", AsyncMock(return_value=[undef_row]))
    monkeypatch.setattr(export_import.repo, "count_filtered", AsyncMock(return_value=1))
    monkeypatch.setattr(export_import.repo, "list_filtered", AsyncMock(return_value=[undef_row]))
    monkeypatch.setattr(export_import.repo, "get_for_update", AsyncMock(side_effect=[undef_row, None]))
    monkeypatch.setattr(export_import.repo, "ids_by_file_name", AsyncMock(return_value=[]))
    monkeypatch.setattr(export_import.repo, "add_op_log", AsyncMock())

    session = _Session()
    # 导出列表 + 导出未定义数据均写入对应审计事件
    excel_all = await export_import.export_filtered_excel(
        session,
        actor=ACTOR,
        access=FULL_ACCESS,
        filters={"file_type": ["产品"]},  # type: ignore[arg-type]
    )
    assert len(excel_all) > 100
    assert events[-1]["event_type"] == "thinktank.knowledge.exported"

    excel_undef = await export_import.export_undefined_excel(session, actor=ACTOR, access=FULL_ACCESS)  # type: ignore[arg-type]
    assert len(excel_undef) > 100
    assert events[-1]["event_type"] == "thinktank.knowledge.export_undefined"

    # 无未定义导出权限时拒绝
    no_undef = KnowledgeAccess.from_levels(
        {"thinktank.file_type.product": "EXPORT", "thinktank.industry_type.none": "EXPORT"}
    )
    with pytest.raises(PermissionDeniedError):
        await export_import.export_undefined_excel(session, actor=ACTOR, access=no_undef)  # type: ignore[arg-type]

    # 上传知识标签：第1行合法更新，第2行非法运营商类型写入跳过明细
    missing_id = uuid.uuid4()
    if str(missing_id).lower() < str(undef_row.id).lower():
        undef_row.id, missing_id = missing_id, undef_row.id
    parsed_rows = [
        {
            "id": str(undef_row.id),
            "file_name": undef_row.file_name,
            "file_type": "产品",
            "operator_type": "电信",
            "industry_type": "教育",
        },
        {
            "id": str(missing_id),
            "file_name": "不存在文件.pdf",
            "file_type": "产品",
            "operator_type": "非法",
            "industry_type": "教育",
        },
    ]
    monkeypatch.setattr(export_import, "parse_sheet_with_fields_async", _parsed(parsed_rows))

    result = await export_import.upload_knowledge_tags(session, actor=ACTOR, access=FULL_ACCESS, content=b"xlsx")  # type: ignore[arg-type]
    assert result["total"] == 2
    assert result["updated"] == 1
    assert result["skipped"] == 1
    assert result["skipped_file"] is not None
    assert undef_row.file_type == "产品"
    assert undef_row.is_defined is True
    assert events[-1]["event_type"] == "thinktank.knowledge.upload_tags"

    # 重复提交无变化的行不再虚增 updated 计数
    monkeypatch.setattr(export_import.repo, "get_for_update", AsyncMock(return_value=undef_row))
    monkeypatch.setattr(export_import, "parse_sheet_with_fields_async", _parsed([parsed_rows[0]]))
    unchanged_res = await export_import.upload_knowledge_tags(session, actor=ACTOR, access=FULL_ACCESS, content=b"xlsx")  # type: ignore[arg-type]
    assert unchanged_res["updated"] == 0
    assert unchanged_res["skipped"] == 0

    # 导出未定义数据超过上限返回 422
    monkeypatch.setattr(export_import.repo, "count_undefined", AsyncMock(return_value=200_000))
    with pytest.raises(ApiError, match="超过上限"):
        await export_import.export_undefined_excel(session, actor=ACTOR, access=FULL_ACCESS)  # type: ignore[arg-type]

    # 原范围无权时返回通用提示（不泄露文件存在性或所属范围），目标范围无权仍提示目标范围
    only_edu = KnowledgeAccess.from_levels(
        {"thinktank.file_type.product": "FULL", "thinktank.industry_type.edu": "FULL"}
    )
    fin_row = _sample_file(file_type="产品", industry_type="金融")
    denied_orig = export_import._check_tag_row_permission(only_edu, fin_row, "产品", "教育") or ""
    assert denied_orig == "文件不存在或无编辑权限"
    assert "金融" not in denied_orig and "产品" not in denied_orig
    assert "目标范围" in (export_import._check_tag_row_permission(only_edu, undef_row, "产品", "金融") or "")

    # 对越权文件即便传入非法枚举值，也直接回通用提示，避免通过校验差异探测越权文件存在性
    monkeypatch.setattr(export_import.repo, "get_for_update", AsyncMock(return_value=fin_row))
    status, reason = await export_import._process_tag_row(
        session,  # type: ignore[arg-type]
        row_dict={"id": str(fin_row.id), "file_name": fin_row.file_name, "operator_type": "非法"},
        actor=ACTOR,
        access=only_edu,
        now=NOW,
    )
    assert (status, reason) == ("skipped", "文件不存在或无编辑权限")


async def test_storage_unavailable_and_upload_rollback_cleanup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    row = _sample_file(file_type="产品", industry_type="金融", storage_path="knowledgeBase/sample.pdf")
    monkeypatch.setattr(knowledge.repo, "get_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=row))
    monkeypatch.setattr(
        knowledge.storage,
        "stream_object",
        AsyncMock(side_effect=knowledge.storage.StorageUnavailableError("timeout")),
    )
    session = _Session()
    with pytest.raises(ApiError, match="文件存储服务暂不可用") as exc_info:
        await knowledge.read_file_content(session, actor=ACTOR, access=FULL_ACCESS, file_id=row.id, for_download=True)  # type: ignore[arg-type]
    assert exc_info.value.http_status == 503

    # 上传对象存储失败返回 503
    monkeypatch.setattr(knowledge_write, "get_settings", lambda: SimpleNamespace(storage_dir=str(tmp_path)))
    monkeypatch.setattr(
        knowledge_write.storage,
        "save_object",
        AsyncMock(side_effect=knowledge_write.storage.StorageUnavailableError("down")),
    )
    with pytest.raises(ApiError, match="上传失败") as up_exc:
        await knowledge_write.upload_knowledge_file(
            session,  # type: ignore[arg-type]
            actor=ACTOR,
            access=FULL_ACCESS,
            filename="方案.pdf",
            content=b"%PDF",
            metadata={"file_type": "产品", "industry_type": "教育"},
        )
    assert up_exc.value.http_status == 503

    # 写库失败触发已上传对象的补偿清理
    monkeypatch.setattr(knowledge_write.storage, "save_object", AsyncMock())
    cleanup_mock = AsyncMock()
    monkeypatch.setattr(knowledge_write.storage, "delete_object", cleanup_mock)
    bad_session = _Session()
    bad_session.flush = AsyncMock(side_effect=RuntimeError("db_boom"))
    with pytest.raises(RuntimeError, match="db_boom"):
        await knowledge_write.upload_knowledge_file(
            bad_session,  # type: ignore[arg-type]
            actor=ACTOR,
            access=FULL_ACCESS,
            filename="方案.pdf",
            content=b"%PDF",
            metadata={"file_type": "产品", "industry_type": "教育"},
        )
    assert cleanup_mock.await_count == 1

    # 删除记录先提交数据库再删对象，对象存储异常不阻断删除
    managed_row = _sample_file(file_type="产品", industry_type="教育")
    managed_row.storage_path = knowledge_write.storage.new_object_key(managed_row.id, "pdf")
    monkeypatch.setattr(knowledge_write.repo, "get_for_update", AsyncMock(return_value=managed_row))
    _hook_events(monkeypatch, knowledge_write)
    monkeypatch.setattr(
        knowledge_write.storage,
        "delete_object",
        AsyncMock(side_effect=knowledge_write.storage.StorageUnavailableError("minio_down")),
    )
    del_session = _Session()
    assert await knowledge_write.delete_knowledge_file(
        del_session, actor=ACTOR, access=FULL_ACCESS, file_id=managed_row.id
    ) == {  # type: ignore[arg-type]
        "deleted": True
    }
    assert del_session.commit.await_count == 1

    # 同步智库专属 6 张码表（未配置时回退默认）
    from app.common import codebook_client

    codebook_client.clear_thinktank_dicts_cache()
    defaults = await codebook_client.get_thinktank_dicts(
        SimpleNamespace(codebook_base_url="", codebook_service_secret="", codebook_timeout_seconds=1.0),
    )
    assert set(defaults) == {
        "file_types",
        "departments",
        "industries",
        "product_types",
        "provinces",
        "market_categories",
    }
    assert defaults["provinces"][0] == "集团"
    assert len(defaults["provinces"]) == 32


def test_http_routes_wire_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _db():  # type: ignore[no-untyped-def]
        yield None

    app.dependency_overrides[get_db_session] = _db
    app.dependency_overrides[knowledge_routes.get_knowledge_access] = lambda: FULL_ACCESS
    for route in iter_api_routes(app):
        for dep in route.dependant.dependencies:
            if dep.name in {"actor", "_"}:
                app.dependency_overrides[dep.call] = lambda: ACTOR

    row_id = uuid.uuid4()
    monkeypatch.setattr(
        knowledge_routes.service,
        "list_knowledge",
        AsyncMock(return_value={"items": [], "total": 0, "page": 1, "page_size": 20}),
    )
    monkeypatch.setattr(
        knowledge_routes.service,
        "get_options",
        AsyncMock(return_value={"file_type": ["产品"], "industry_type": ["教育"]}),
    )
    monkeypatch.setattr(
        knowledge_routes.service,
        "toggle_favorite",
        AsyncMock(return_value={"id": str(row_id), "is_favorited": True}),
    )

    async def _single():
        yield b"hello"

    monkeypatch.setattr(
        knowledge_routes.service,
        "stream_file_content",
        AsyncMock(
            return_value=knowledge_preview.FileStreamResult(
                stream=_single(), filename="测试文件.txt", media_type="text/plain", content_length=5
            )
        ),
    )

    try:
        client = TestClient(app)
        assert client.get("/api/v1/thinktank/knowledge").status_code == 200
        assert client.get("/api/v1/thinktank/knowledge/access").status_code == 200
        assert client.get("/api/v1/thinktank/knowledge/options").status_code == 200
        assert client.post(f"/api/v1/thinktank/knowledge/{row_id}/favorite").json()["data"]["is_favorited"] is True
        dl = client.get(f"/api/v1/thinktank/knowledge/{row_id}/download")
        assert dl.status_code == 200
        assert dl.content == b"hello"
        assert "attachment" in dl.headers["content-disposition"]
    finally:
        app.dependency_overrides.clear()


async def test_stream_file_content_and_commit_orphan_cleanup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    row = _sample_file(storage_path="knowledge/stream.pdf")
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge/stream.pdf").write_bytes(b"%PDF-1.4 stream-data")
    monkeypatch.setattr(
        knowledge, "get_settings", lambda: SimpleNamespace(storage_dir=str(tmp_path), minio_endpoint="")
    )
    monkeypatch.setattr(knowledge.repo, "get_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "add_op_log", AsyncMock())
    _hook_events(monkeypatch, knowledge)

    res = await knowledge.stream_file_content(
        _Session(),  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        for_download=True,
    )
    chunks = [chunk async for chunk in res.stream]
    assert b"".join(chunks) == b"%PDF-1.4 stream-data"

    # commit 阶段抛错：另开会话确认确实没落库才删对象；其实已落库（回包时断连）或确认不了，都留着对象不删
    monkeypatch.setattr(knowledge_write, "get_settings", lambda: SimpleNamespace(storage_dir=str(tmp_path)))
    monkeypatch.setattr(knowledge_write.storage, "save_object", AsyncMock())
    for committed, deletes in ((False, 1), (True, 0), (None, 0)):
        cleanup_mock = AsyncMock()
        monkeypatch.setattr(storage_cleanup.storage, "delete_object", cleanup_mock)
        check = AsyncMock(return_value=committed)
        monkeypatch.setattr(storage_cleanup, "row_committed", check)
        commit_fail_session = _Session()
        commit_fail_session.commit = AsyncMock(side_effect=RuntimeError("commit_boom"))
        with pytest.raises(RuntimeError, match="commit_boom"):
            await knowledge_write.upload_knowledge_file(
                commit_fail_session,  # type: ignore[arg-type]
                actor=ACTOR,
                access=FULL_ACCESS,
                filename="方案.pdf",
                content=b"%PDF",
                metadata={"file_type": "产品", "industry_type": "教育"},
            )
        assert check.await_args.args[0] is KnowledgeFile
        assert cleanup_mock.await_count == deletes


async def test_filename_strips_path_components_and_rename_preserves_preview_routing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(knowledge_write, "get_settings", lambda: preview_settings(tmp_path))
    monkeypatch.setattr(knowledge, "get_settings", lambda: preview_settings(tmp_path))
    no_pdf_tools(monkeypatch)
    _hook_events(monkeypatch, knowledge_write, knowledge)
    monkeypatch.setattr(knowledge_write.repo, "add_op_log", AsyncMock())
    monkeypatch.setattr(knowledge_write.repo, "is_favorited", AsyncMock(return_value=False))
    monkeypatch.setattr(knowledge.repo, "add_op_log", AsyncMock())
    monkeypatch.setattr(knowledge.repo, "is_favorited", AsyncMock(return_value=False))

    session = _Session()
    created = await knowledge_write.upload_knowledge_file(
        session,  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        filename=r"C:\Users\demo\..\..\行业方案.pdf",
        content=b"%PDF-1.7 body",
        metadata={"file_type": "产品", "industry_type": "教育"},
    )
    assert created["file_name"] == "行业方案.pdf"

    row: KnowledgeFile = session.added[0]
    monkeypatch.setattr(knowledge_write.repo, "get_for_update", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=row))

    # 改名是展示名称：/ 和 \\ 原样保留（名称不参与拼存储路径），只去掉控制字符，拒绝空名和纯点号
    renamed = await knowledge_write.update_metadata(
        session,  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        data={"version": 1, "file_name": "2024/2025 年度\r\n汇报.docx"},
    )
    assert renamed["file_name"] == "2024/2025 年度汇报.docx"
    assert row.storage_path.startswith("knowledgeBase/")

    for bad_name in ("  ", "\x00", "..", "."):
        with pytest.raises(ApiError, match="不能为空"):
            await knowledge_write.update_metadata(
                session,  # type: ignore[arg-type]
                actor=ACTOR,
                access=FULL_ACCESS,
                file_id=row.id,
                data={"version": 2, "file_name": bad_name},
            )

    # PDF 改名为 .docx 或 .txt 后，仍按不可变 storage_path 识别为 PDF，既不送 LibreOffice 也不当 text/plain
    preview_res = await knowledge.preview_knowledge(session, actor=ACTOR, access=FULL_ACCESS, file_id=row.id)  # type: ignore[arg-type]
    assert preview_res["preview"]["mode"] == "pdf"
    assert knowledge_preview.is_pdf_file(row) is True
    assert knowledge.office_preview.office_extension(row.file_name, row.file_suffix, row.storage_path) is None

    await knowledge_write.update_metadata(
        session,  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        data={"version": 2, "file_name": "伪装文本.txt"},
    )
    preview_txt_name = await knowledge.preview_knowledge(session, actor=ACTOR, access=FULL_ACCESS, file_id=row.id)  # type: ignore[arg-type]
    assert preview_txt_name["preview"]["mode"] == "pdf"
    dl = await knowledge.read_file_content(session, actor=ACTOR, access=FULL_ACCESS, file_id=row.id, for_download=True)  # type: ignore[arg-type]
    assert dl.media_type == "application/pdf"
    assert dl.content == b"%PDF-1.7 body"


async def test_retired_codebook_value_does_not_block_editing_other_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """码表停用或改名后，旧值留在记录上：改别的字段照常保存，只有把它改成新的非法值才 422。"""

    row = _sample_file(product_type="已停用产品", market_category="旧市场类别")
    monkeypatch.setattr(knowledge_write, "get_thinktank_dicts", AsyncMock(return_value={}))
    monkeypatch.setattr(knowledge_write.repo, "get_for_update", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge_write.repo, "add_op_log", AsyncMock())
    monkeypatch.setattr(knowledge_write.repo, "is_favorited", AsyncMock(return_value=False))
    _hook_events(monkeypatch, knowledge_write)
    session = _Session()
    # 前端保存带全部字段
    full = {field: getattr(row, field) for field in knowledge_write.EDITABLE_FIELDS}

    out = await knowledge_write.update_metadata(
        session,  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        data={**full, "version": 1, "remark": "补充说明"},
    )
    assert out["remark"] == "补充说明"
    assert out["product_type"] == "已停用产品"

    with pytest.raises(ApiError, match="不支持的产品类型"):
        await knowledge_write.update_metadata(
            session,  # type: ignore[arg-type]
            actor=ACTOR,
            access=FULL_ACCESS,
            file_id=row.id,
            data={**full, "version": 2, "product_type": "另一个不存在的产品"},
        )


async def test_tag_import_keeps_retired_codebook_values(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _sample_file(file_type="", is_defined=False, market_category="旧市场类别")
    monkeypatch.setattr(export_import.repo, "get_for_update", AsyncMock(return_value=row))
    monkeypatch.setattr(export_import.repo, "add_op_log", AsyncMock())
    # 「导出未定义」回传整行：没改的旧值不拦，补上的文件类型照常写入
    row_dict = {field: str(getattr(row, field) or "") for field in export_import.TAG_WRITABLE_FIELDS}
    row_dict.update({"id": str(row.id), "file_type": "产品"})
    status, reason = await export_import._process_tag_row(
        _Session(),  # type: ignore[arg-type]
        row_dict=row_dict,
        actor=ACTOR,
        access=FULL_ACCESS,
        now=NOW,
        dicts={},
    )
    assert (status, reason) == ("updated", None)
    assert row.file_type == "产品"
    assert row.market_category == "旧市场类别"


async def test_preview_and_favorite_return_404_when_deleted_concurrently(monkeypatch: pytest.MonkeyPatch) -> None:
    """删除在途时 FOR KEY SHARE 等它提交后读不到行：回 404，不去插日志、收藏撞外键回 500。"""

    add_log = AsyncMock()
    set_fav = AsyncMock()
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=None))
    monkeypatch.setattr(knowledge.repo, "add_op_log", add_log)
    monkeypatch.setattr(knowledge.repo, "set_favorite", set_fav)
    session = _Session()
    missing = uuid.uuid4()
    with pytest.raises(NotFoundError):
        await knowledge.preview_knowledge(session, actor=ACTOR, access=FULL_ACCESS, file_id=missing)  # type: ignore[arg-type]
    for favorite in (True, False):
        with pytest.raises(NotFoundError):
            await knowledge.toggle_favorite(
                session,  # type: ignore[arg-type]
                actor=ACTOR,
                access=FULL_ACCESS,
                file_id=missing,
                favorite=favorite,
            )
    add_log.assert_not_awaited()
    set_fav.assert_not_awaited()


async def test_download_returns_404_and_closes_stream_when_deleted_while_opening(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    row = _sample_file(storage_path="knowledge/doc.pdf")
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge/doc.pdf").write_bytes(b"%PDF-1.4 sample")
    monkeypatch.setattr(knowledge, "get_settings", lambda: preview_settings(tmp_path))
    monkeypatch.setattr(knowledge.repo, "get_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=None))
    add_log = AsyncMock()
    monkeypatch.setattr(knowledge.repo, "add_op_log", add_log)
    close = AsyncMock()
    monkeypatch.setattr(knowledge.storage, "close_stream", close)

    with pytest.raises(NotFoundError):
        await knowledge.stream_file_content(
            _Session(),  # type: ignore[arg-type]
            actor=ACTOR,
            access=FULL_ACCESS,
            file_id=row.id,
            for_download=True,
        )
    close.assert_awaited_once()
    add_log.assert_not_awaited()


def _tag_row(row: KnowledgeFile, **changes: str) -> dict[str, str]:
    """「导出未定义数据」导出的一行（带版本号），再按 changes 改几格。"""

    out = export_import._undefined_row(row)
    out.update(changes)
    return {key: str(value) for key, value in out.items()}


async def _import_one(row_dict: dict[str, str]) -> tuple[str, str | None]:
    return await export_import._process_tag_row(
        _Session(),  # type: ignore[arg-type]
        row_dict=row_dict,
        actor=ACTOR,
        access=FULL_ACCESS,
        now=NOW,
        dicts={},
    )


async def test_tag_import_skips_rows_changed_since_export(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _sample_file(version=3, remark="")
    monkeypatch.setattr(export_import.repo, "get_for_update", AsyncMock(return_value=row))
    monkeypatch.setattr(export_import.repo, "add_op_log", AsyncMock())
    exported = _tag_row(row)
    assert exported["version"] == "3"

    # 导出后别人改过（版本 3 → 4）：有改动的行跳过，不覆盖别人的修改
    row.version = 4
    status, reason = await _import_one({**exported, "remark": "导出后补的备注"})
    assert status == "skipped"
    assert reason is not None and "版本 3 → 4" in reason
    assert row.remark == ""
    # 没有改动的行不拦
    assert await _import_one(exported) == ("unchanged", None)
    # 版本号对得上照常写入；Excel 里数字写成 4.0 也认
    assert await _import_one({**exported, "version": "4.0", "remark": "导出后补的备注"}) == ("updated", None)
    assert row.remark == "导出后补的备注" and row.version == 5
    # 没有版本号这一列（旧模板）照旧写入
    legacy = {k: v for k, v in exported.items() if k != "version"}
    assert await _import_one({**legacy, "remark": "旧模板"}) == ("updated", None)
    assert (await _import_one({**exported, "version": "abc", "remark": "x"}))[0] == "skipped"
    assert (await _import_one({**exported, "version": "inf", "remark": "x"}))[0] == "skipped"
    assert (await _import_one({**exported, "version": "6.5", "remark": "x"}))[0] == "skipped"


async def test_tag_import_by_name_refuses_to_guess_between_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _sample_file()
    ids_by_name = AsyncMock(return_value=[row.id, uuid.uuid4()])
    get_for_update = AsyncMock(return_value=row)
    monkeypatch.setattr(export_import.repo, "ids_by_file_name", ids_by_name)
    monkeypatch.setattr(export_import.repo, "get_for_update", get_for_update)
    monkeypatch.setattr(export_import.repo, "add_op_log", AsyncMock())
    by_name = {"file_name": row.file_name, "remark": "按名称改"}

    status, reason = await _import_one(by_name)
    assert status == "skipped" and reason is not None and "文件ID" in reason
    get_for_update.assert_not_awaited()
    # 只在这个人看得到的范围里数同名，不泄露看不到的文件
    assert ids_by_name.await_args.kwargs["access"] is FULL_ACCESS

    ids_by_name.return_value = [row.id]
    assert await _import_one(by_name) == ("updated", None)
    assert row.remark == "按名称改"


async def test_unfavorite_works_after_scope_revoked(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _sample_file(file_type="产品", industry_type="金融")
    events = _hook_events(monkeypatch, knowledge)
    monkeypatch.setattr(knowledge.repo, "get_for_key_share", AsyncMock(return_value=row))
    monkeypatch.setattr(knowledge.repo, "set_favorite", AsyncMock(return_value=True))
    monkeypatch.setattr(knowledge.repo, "add_op_log", AsyncMock())
    no_finance = KnowledgeAccess.from_levels(
        {"thinktank.file_type.product": "READ", "thinktank.industry_type.edu": "READ"}
    )
    session = _Session()

    with pytest.raises(PermissionDeniedError):
        await knowledge.toggle_favorite(session, actor=ACTOR, access=no_finance, file_id=row.id, favorite=True)  # type: ignore[arg-type]
    res = await knowledge.toggle_favorite(session, actor=ACTOR, access=no_finance, file_id=row.id, favorite=False)  # type: ignore[arg-type]
    assert res == {"id": str(row.id), "is_favorited": False}
    assert events[-1]["event_type"] == "thinktank.knowledge.unfavorited"


async def test_upload_cleans_up_object_when_request_cancelled(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(knowledge_write, "get_settings", lambda: SimpleNamespace(storage_dir=str(tmp_path)))
    monkeypatch.setattr(knowledge_write.storage, "save_object", AsyncMock())
    delete = AsyncMock()
    monkeypatch.setattr(storage_cleanup.storage, "delete_object", delete)
    _hook_events(monkeypatch, knowledge_write)
    monkeypatch.setattr(knowledge_write.repo, "add_op_log", AsyncMock())
    session = _Session()
    session.flush = AsyncMock(side_effect=asyncio.CancelledError())  # 客户端断开，请求被取消
    with pytest.raises(asyncio.CancelledError):
        await knowledge_write.upload_knowledge_file(
            session,  # type: ignore[arg-type]
            actor=ACTOR,
            access=FULL_ACCESS,
            filename="方案.pdf",
            content=b"%PDF",
            metadata={"file_type": "产品", "industry_type": "教育"},
        )
    delete.assert_awaited_once()  # COMMIT 之前取消的，一定没落库，直接删


async def test_delete_succeeds_even_if_local_object_removal_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _sample_file()
    row.storage_path = knowledge_write.storage.new_object_key(row.id, "pdf")
    monkeypatch.setattr(knowledge_write.repo, "get_for_update", AsyncMock(return_value=row))
    _hook_events(monkeypatch, knowledge_write)
    monkeypatch.setattr(knowledge_write, "drop_preview_cache", AsyncMock())
    monkeypatch.setattr(storage_cleanup.storage, "delete_object", AsyncMock(side_effect=PermissionError("ro fs")))
    session = _Session()
    assert await knowledge_write.delete_knowledge_file(
        session,  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
    ) == {"deleted": True}
    assert session.commit.await_count == 1


async def test_upload_slots_cap_concurrent_uploads() -> None:
    from app.core import upload_slots

    entered = 0
    release = asyncio.Event()

    async def _upload() -> None:
        nonlocal entered
        async with upload_slots.hold():
            entered += 1
            await release.wait()

    tasks = [asyncio.create_task(_upload()) for _ in range(upload_slots.MAX_UPLOADS + 2)]
    await asyncio.sleep(0)
    assert entered == upload_slots.MAX_UPLOADS  # 多出来的排队，请求体还没读、不占内存
    release.set()
    await asyncio.gather(*tasks)
    assert entered == upload_slots.MAX_UPLOADS + 2


async def test_tag_upload_leaves_columns_missing_from_the_sheet_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    """标签表只带了「文件ID」「备注」两列：只改备注，表里没有的文件类型、行业等不能被清空。"""

    from io import BytesIO

    from openpyxl import Workbook

    row = _sample_file(file_type="产品", industry_type="教育", operator_type="电信", remark="")
    _hook_events(monkeypatch, export_import)
    monkeypatch.setattr(export_import.repo, "get_for_update", AsyncMock(return_value=row))
    monkeypatch.setattr(export_import.repo, "add_op_log", AsyncMock())
    headers = {spec.field: spec.header for spec in export_import.UNDEFINED_TAG_COLUMNS}
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append([headers["id"], headers["remark"]])
    sheet.append([str(row.id), "只改备注"])
    buffer = BytesIO()
    book.save(buffer)

    result = await export_import.upload_knowledge_tags(
        _Session(),  # type: ignore[arg-type]
        actor=ACTOR,
        access=FULL_ACCESS,
        content=buffer.getvalue(),
    )
    assert result["updated"] == 1
    assert (row.remark, row.file_type, row.industry_type, row.operator_type) == ("只改备注", "产品", "教育", "电信")
