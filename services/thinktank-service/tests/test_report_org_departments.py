"""报告库「交付部门」改接公司组织架构（iam_departments）：拉取、回退、写校验与批量标签导入。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from platform_common.actors import Actor
from platform_common.errors import ApiError, DependencyUnavailableError

from app.common import iam_departments
from app.common.iam_departments import OrgDepartment, active_department_paths, resolve_org_department
from app.common.security import LibraryAccess
from app.library.application import export_import, library_write
from app.library.application.library_write import UploadPayload
from app.library.domain.models import ReportFile
from app.library.domain.specs import REPORT_SPEC
from tests.helpers import preview_settings

ACTOR = Actor(id="u1", name="测试管理员")
FULL_ACCESS = LibraryAccess(level="FULL", allow_download=True)
NOW = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)

SAMPLE_DEPTS = [
    OrgDepartment(id="d1", parent_id=None, name="研究中心", path="研究中心", active=True),
    OrgDepartment(id="d2", parent_id="d1", name="行业研究部", path="研究中心 / 行业研究部", active=True),
    OrgDepartment(id="d3", parent_id=None, name="研发部", path="研发部", active=True),
    OrgDepartment(id="d4", parent_id="d3", name="综合组", path="研发部 / 综合组", active=True),
    OrgDepartment(id="d5", parent_id="d1", name="综合组", path="研究中心 / 综合组", active=True),
    OrgDepartment(id="d6", parent_id=None, name="旧事业部", path="旧事业部", active=False),
]


class _FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, row: Any) -> None:
        self.added.append(row)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None


def _sample_report(**overrides: Any) -> ReportFile:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "report_name": "行业研究报告",
        "project_name": "",
        "customer_name": "",
        "report_type": "行业研究",
        "industry_tags": "党政",
        "region_tag": "",
        "delivery_dept": "研发部",
        "participants": "",
        "is_temp_support": "",
        "delivery_date": "",
        "summary": "",
        "keywords": "",
        "data_sources": "",
        "uploaded_at": NOW,
        "file_suffix": "PDF",
        "file_size_bytes": 128,
        "storage_path": "",
        "content_text": "",
        "remark": "",
        "is_defined": True,
        "version": 1,
        "created_at": NOW,
        "created_by_id": "u1",
        "created_by_name": "测试管理员",
        "updated_at": NOW,
        "updated_by_id": "u1",
        "updated_by_name": "测试管理员",
    }
    base.update(overrides)
    return ReportFile(**base)


def test_resolve_org_department_rules() -> None:
    assert active_department_paths(SAMPLE_DEPTS) == [
        "研究中心",
        "研究中心 / 行业研究部",
        "研发部",
        "研发部 / 综合组",
        "研究中心 / 综合组",
    ]
    assert resolve_org_department("", SAMPLE_DEPTS) == ("", "")
    assert resolve_org_department("研发部", SAMPLE_DEPTS) == ("研发部", "")
    assert resolve_org_department("行业研究部", SAMPLE_DEPTS) == ("研究中心 / 行业研究部", "")
    assert resolve_org_department("研究中心/行业研究部", SAMPLE_DEPTS) == ("研究中心 / 行业研究部", "")
    assert resolve_org_department("研究中心>行业研究部", SAMPLE_DEPTS) == ("研究中心 / 行业研究部", "")

    val, err = resolve_org_department("综合组", SAMPLE_DEPTS)
    assert val == "" and "多个部门" in err

    val, err = resolve_org_department("旧事业部", SAMPLE_DEPTS)
    assert val == "" and "已停用" in err

    val, err = resolve_org_department("政企部", SAMPLE_DEPTS)
    assert val == "" and "不在组织架构中" in err


async def test_get_org_departments_http_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    iam_departments.clear_org_departments_cache()
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/internal/v1/departments"
        assert request.headers["X-Internal-Service"] == "thinktank-service"
        assert request.headers["X-Internal-Token"] == "iam-sec"
        if calls == 1:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "items": [
                            {"id": "d1", "parent_id": None, "name": "研究部", "path": "研究部", "status": "active"},
                            {"id": "d2", "parent_id": None, "name": "旧部", "path": "旧部", "status": "disabled"},
                        ]
                    }
                },
            )
        return httpx.Response(503, json={"message": "down"})

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    monkeypatch.setattr(iam_departments, "_get_client", lambda: client)
    settings = SimpleNamespace(
        iam_base_url="http://iam.local", iam_service_secret="iam-sec", iam_authorize_timeout_seconds=1.0
    )
    try:
        items = await iam_departments.get_org_departments(settings)
        assert [d.path for d in items] == ["研究部", "旧部"]
        assert active_department_paths(items) == ["研究部"]

        # 非严格模式（下拉选项）出错时回退最近一次成功快照
        fallback = await iam_departments.get_org_departments(settings, strict=False)
        assert [d.path for d in fallback] == ["研究部", "旧部"]

        # 严格模式（写入校验）出错直接抛 503，不拿旧快照放行
        with pytest.raises(DependencyUnavailableError):
            await iam_departments.get_org_departments(settings, strict=True)

        # 未配置 IAM 时：非严格返回空，严格抛 503
        empty = SimpleNamespace(iam_base_url="", iam_service_secret="", iam_authorize_timeout_seconds=1.0)
        assert await iam_departments.get_org_departments(empty, strict=False) == []
        with pytest.raises(DependencyUnavailableError):
            await iam_departments.get_org_departments(empty, strict=True)
    finally:
        await client.aclose()
        iam_departments.clear_org_departments_cache()


async def test_report_upload_and_update_validate_org_department(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(library_write, "get_settings", lambda: preview_settings(tmp_path))
    monkeypatch.setattr(library_write, "enqueue_event", AsyncMock())
    monkeypatch.setattr(library_write.repo, "add_op_log", AsyncMock())
    monkeypatch.setattr(library_write.repo, "is_favorited", AsyncMock(return_value=False))
    monkeypatch.setattr(library_write, "get_org_departments", AsyncMock(return_value=SAMPLE_DEPTS))

    session = _FakeSession()
    # 上传时非组织架构部门（如旧客户部门码表里的「政企部」）被拦下
    with pytest.raises(ApiError, match="不在组织架构中"):
        await library_write.upload_file(
            session,  # type: ignore[arg-type]
            REPORT_SPEC,
            actor=ACTOR,
            access=FULL_ACCESS,
            payload=UploadPayload(filename="a.pdf", content=b"%PDF-1.7", metadata={"delivery_dept": "政企部"}),
        )

    # 填唯一子部门简称会自动规范为完整路径
    created = await library_write.upload_file(
        session,  # type: ignore[arg-type]
        REPORT_SPEC,
        actor=ACTOR,
        access=FULL_ACCESS,
        payload=UploadPayload(filename="a.pdf", content=b"%PDF-1.7", metadata={"delivery_dept": "行业研究部"}),
    )
    assert created["delivery_dept"] == "研究中心 / 行业研究部"

    # 已有记录的交付部门后来停用了：改别的字段不拦，改到别的停用部门才拦
    row = _sample_report(delivery_dept="旧事业部")
    monkeypatch.setattr(library_write.repo, "get_for_update", AsyncMock(return_value=row))
    updated = await library_write.update_metadata(
        session,  # type: ignore[arg-type]
        REPORT_SPEC,
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        data={"version": 1, "delivery_dept": "旧事业部", "remark": "只改备注"},
    )
    assert updated["delivery_dept"] == "旧事业部" and updated["remark"] == "只改备注"

    # 改成非组织架构或已停用的部门被拦；清空允许
    with pytest.raises(ApiError, match="不在组织架构中"):
        await library_write.update_metadata(
            session,  # type: ignore[arg-type]
            REPORT_SPEC,
            actor=ACTOR,
            access=FULL_ACCESS,
            file_id=row.id,
            data={"version": 2, "delivery_dept": "政企部"},
        )
    cleared = await library_write.update_metadata(
        session,  # type: ignore[arg-type]
        REPORT_SPEC,
        actor=ACTOR,
        access=FULL_ACCESS,
        file_id=row.id,
        data={"version": 2, "delivery_dept": ""},
    )
    assert cleared["delivery_dept"] == ""
    with pytest.raises(ApiError, match="已停用"):
        await library_write.update_metadata(
            session,  # type: ignore[arg-type]
            REPORT_SPEC,
            actor=ACTOR,
            access=FULL_ACCESS,
            file_id=row.id,
            data={"version": 3, "delivery_dept": "旧事业部"},
        )


async def test_report_upload_tags_validates_org_department_and_fetches_once(monkeypatch: pytest.MonkeyPatch) -> None:
    r1 = _sample_report(id=uuid.UUID("00000000-0000-0000-0000-000000000001"), delivery_dept="")
    r2 = _sample_report(id=uuid.UUID("00000000-0000-0000-0000-000000000002"), delivery_dept="")
    fetch_mock = AsyncMock(return_value=SAMPLE_DEPTS)
    monkeypatch.setattr(export_import, "get_org_departments", fetch_mock)
    monkeypatch.setattr(export_import, "enqueue_event", AsyncMock())
    monkeypatch.setattr(export_import.repo, "add_op_log", AsyncMock())
    monkeypatch.setattr(export_import.repo, "get_for_update", AsyncMock(side_effect=[r1, r2]))
    parsed = [
        {"id": str(r1.id), "delivery_dept": "行业研究部"},
        {"id": str(r2.id), "delivery_dept": "政企部"},
    ]
    present = frozenset({"id", "delivery_dept"})
    monkeypatch.setattr(export_import, "parse_sheet_with_fields_async", AsyncMock(return_value=(parsed, present)))

    res = await export_import.upload_tags(_FakeSession(), REPORT_SPEC, actor=ACTOR, content=b"xlsx")  # type: ignore[arg-type]
    assert res["updated"] == 1 and res["skipped"] == 1 and res["skipped_file"] is not None
    assert r1.delivery_dept == "研究中心 / 行业研究部"
    assert r2.delivery_dept == ""
    assert fetch_mock.await_count == 1
