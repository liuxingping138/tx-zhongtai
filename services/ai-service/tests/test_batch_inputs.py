"""批量任务：只跑上线版本，本次数据单独上传、按上线版本校验列，输入和码表冻结进任务。"""

from typing import Any

import pytest
from platform_common.errors import ApiError, PermissionDeniedError

from app.application import batch_start, releases
from app.application.sheets import read_sheet
from app.core import storage
from app.core.config import get_settings
from app.domain.categories import FULL_ACCESS, CategoryAccess
from app.domain.models import TemplateRelease
from app.repositories import batch_runs as repo
from app.repositories import prompts as prompt_repo
from app.repositories import releases as release_repo
from tests.helpers import ACTOR, NOW, PROMPT_ID, RELEASE_ID, FakeSession, noop, release, run, template, xlsx


def _online(monkeypatch: pytest.MonkeyPatch, item: TemplateRelease | None, **draft: Any) -> list[Any]:
    """模板草稿已经改成引用 @【草稿列】，上线版本仍引用 @【名称】：批量任务必须按上线版本。"""

    added: list[Any] = []

    async def get(*_: Any, **__: Any) -> Any:
        values = {"content": "草稿：@【草稿列】", "release_id": RELEASE_ID if item else None, **draft}
        return template(**values)

    async def by_ids(_session: Any, ids: list[str]) -> dict[str, TemplateRelease]:
        return {item.id: item} if item and item.id in ids else {}

    monkeypatch.setattr(prompt_repo, "get", get)
    monkeypatch.setattr(release_repo, "by_ids", by_ids)
    monkeypatch.setattr(repo, "active_for_prompt", noop)
    monkeypatch.setattr(repo, "mark_stale_interrupted", noop)
    monkeypatch.setattr(repo, "add", lambda _session, row: added.append(row))
    monkeypatch.setattr(batch_start, "enqueue_event", noop)
    monkeypatch.setattr(get_settings(), "baidu_api_key", "test")
    return added


async def test_start_runs_the_release_with_its_own_file(monkeypatch: pytest.MonkeyPatch) -> None:
    added = _online(monkeypatch, release(), excel_name="样本.xlsx")
    sample = xlsx([["草稿列"], ["样本"]])
    storage.write_atomic(storage.prompt_file(PROMPT_ID, "excel"), sample)
    upload = (r"C:\fakepath\正式.xlsx", xlsx([["名称"], ["甲"], ["乙"], ["丙"]]))
    data = await batch_start.start_run(
        FakeSession(),  # type: ignore[arg-type]
        ACTOR,
        FULL_ACCESS,
        {"prompt_id": PROMPT_ID, "limit": 2},
        upload=upload,
    )
    created = added[0]
    assert (created.prompt_content, created.release_no, created.source) == ("企业：@【名称】", 3, "manual")
    assert (data["input_name"], data["total_count"], data["row_limit"], data["run_mode"]) == ("正式.xlsx", 2, 2, "test")
    assert (storage.run_dir(data["id"]) / "source.xlsx").read_bytes() == upload[1]
    # 模板的测试样本只给试发、样本试跑用，正式任务不碰它。
    assert storage.prompt_file(PROMPT_ID, "excel").read_bytes() == sample


async def test_limit_covering_every_row_is_a_full_run(monkeypatch: pytest.MonkeyPatch) -> None:
    _online(monkeypatch, release())
    data = await batch_start.start_run(
        FakeSession(),  # type: ignore[arg-type]
        ACTOR,
        FULL_ACCESS,
        {"prompt_id": PROMPT_ID, "limit": 10},
        upload=("a.xlsx", xlsx([["名称"], ["甲"], ["乙"]])),
    )
    assert (data["total_count"], data["row_limit"], data["run_mode"]) == (2, 0, "all")


async def test_unreleased_template_cannot_start_a_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    _online(monkeypatch, None)
    with pytest.raises(ApiError, match="还没有上线"):
        await batch_start.preview_input(FakeSession(), FULL_ACCESS, PROMPT_ID, ("a.xlsx", xlsx([["名称"], ["甲"]])))  # type: ignore[arg-type]


async def test_preview_reports_release_and_model_without_creating_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    added = _online(monkeypatch, release())
    summary = await batch_start.preview_input(
        FakeSession(),  # type: ignore[arg-type]
        FULL_ACCESS,
        PROMPT_ID,
        ("数据.xlsx", xlsx([["名称", "备注"], ["甲", ""], ["乙", ""]])),
    )
    assert summary == {
        "name": "数据.xlsx",
        "rows": 2,
        "headers": ["名称", "备注"],
        "version": "release",
        "release_no": 3,
        "draft_version": None,
        "model_name": "百度-DeepSeek-V3.2",
    }
    assert added == []


async def test_running_task_is_reported_before_the_file_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    _online(monkeypatch, release())

    async def busy(*_: Any, **__: Any) -> Any:
        return run(status="running", done_count=3, total_count=9)

    monkeypatch.setattr(repo, "active_for_prompt", busy)
    with pytest.raises(ApiError) as conflict:
        await batch_start.preview_input(FakeSession(), FULL_ACCESS, PROMPT_ID, ("坏文件.xlsx", b"not excel"))  # type: ignore[arg-type]
    assert conflict.value.http_status == 409 and "3/9" in conflict.value.message


async def test_release_code_table_is_frozen_into_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    _online(monkeypatch, release(code_table="scenarios"))

    async def fetch(_name: str) -> str:
        return "一级行业\t一级场景\n教育行业\t智慧校园"

    monkeypatch.setattr(releases, "fetch_code_table", fetch)
    data = await batch_start.start_run(
        FakeSession(),  # type: ignore[arg-type]
        ACTOR,
        FULL_ACCESS,
        {"prompt_id": PROMPT_ID},
        upload=("a.xlsx", xlsx([["名称"], ["甲"]])),
    )
    code = storage.run_dir(data["id"]) / storage.PROMPT_FILES["code"]
    assert code.read_text(encoding="utf-8").endswith("智慧校园")


@pytest.mark.parametrize(
    "name,rows,message",
    [
        ("data.csv", [["名称"], ["甲"]], ".xlsx"),
        ("data.xlsx", [["草稿列"], ["甲"]], "缺少模板引用的列：名称"),
        ("data.xlsx", [["名称"]], "没有数据行"),
    ],
)
async def test_invalid_input_is_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, rows: list[list[str]], message: str
) -> None:
    _online(monkeypatch, release())
    with pytest.raises(ApiError, match=message):
        await batch_start.preview_input(FakeSession(), FULL_ACCESS, PROMPT_ID, (name, xlsx(rows)))  # type: ignore[arg-type]


async def test_blank_template_lists_the_release_columns(monkeypatch: pytest.MonkeyPatch) -> None:
    content = "@【名称】在@【地区】，对照@【上传码表】再看一遍@【名称】"
    _online(monkeypatch, release(content=content))
    data, filename = await batch_start.input_template(FakeSession(), FULL_ACCESS, PROMPT_ID)  # type: ignore[arg-type]
    # 草稿引用的「草稿列」不算；码表不是列；重复引用只出一列。
    assert read_sheet(data) == (["名称", "地区"], [])
    assert filename == "企业行业-第3版数据模板.xlsx"
    # 照模板填一行就能通过发起前的列检查。
    filled = xlsx([["名称", "地区"], ["甲", "北京"]])
    summary = await batch_start.preview_input(FakeSession(), FULL_ACCESS, PROMPT_ID, ("填好的.xlsx", filled))  # type: ignore[arg-type]
    assert summary["rows"] == 1


@pytest.mark.parametrize(
    "item,access,error,message",
    [
        (None, FULL_ACCESS, ApiError, "还没有上线"),
        (release(content="不引用列"), FULL_ACCESS, ApiError, "任意 .xlsx"),
        (release(), CategoryAccess(readable=frozenset({"policy"}), editable=frozenset()), PermissionDeniedError, None),
    ],
)
async def test_blank_template_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    item: TemplateRelease | None,
    access: CategoryAccess,
    error: type[Exception],
    message: str | None,
) -> None:
    _online(monkeypatch, item)
    with pytest.raises(error, match=message):
        await batch_start.input_template(FakeSession(), access, PROMPT_ID)  # type: ignore[arg-type]


async def test_read_only_category_cannot_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    _online(monkeypatch, release())
    access = CategoryAccess(readable=frozenset({"policy"}), editable=frozenset())
    with pytest.raises(PermissionDeniedError):
        await batch_start.preview_input(FakeSession(), access, PROMPT_ID, ("data.xlsx", xlsx([["名称"], ["甲"]])))  # type: ignore[arg-type]


async def test_draft_runs_without_waiting_for_a_release(monkeypatch: pytest.MonkeyPatch) -> None:
    """批量任务可以跑已保存的草稿：按草稿引用的列检查数据，提示词冻结进任务，记下是哪次保存的草稿。"""

    added = _online(monkeypatch, None)
    upload = ("a.xlsx", xlsx([["草稿列"], ["甲"]]))
    values = {"prompt_id": PROMPT_ID, "version": "draft"}
    data = await batch_start.start_run(FakeSession(), ACTOR, FULL_ACCESS, values, upload=upload)  # type: ignore[arg-type]
    created = added[0]
    assert (created.prompt_content, created.release_no, created.draft_saved_at) == ("草稿：@【草稿列】", None, NOW)
    assert (data["release_no"], data["draft_saved_at"]) == (None, "2026-10-15 11:00:00")
    with pytest.raises(ApiError, match="缺少模板引用的列：草稿列"):
        await batch_start.preview_input(
            FakeSession(),  # type: ignore[arg-type]
            FULL_ACCESS,
            PROMPT_ID,
            ("b.xlsx", xlsx([["名称"], ["甲"]])),
            version="draft",
        )
    content, name = await batch_start.input_template(FakeSession(), FULL_ACCESS, PROMPT_ID, version="draft")  # type: ignore[arg-type]
    assert name == "企业行业-草稿数据模板.xlsx" and read_sheet(content)[0] == ["草稿列"]


@pytest.mark.parametrize(("draft", "message"), [({"content": " "}, "提示词还是空的"), ({"model_id": ""}, "还没选模型")])
async def test_draft_needs_a_prompt_and_a_model(
    monkeypatch: pytest.MonkeyPatch, draft: dict[str, str], message: str
) -> None:
    _online(monkeypatch, None, **draft)
    with pytest.raises(ApiError, match=message):
        await batch_start.preview_input(
            FakeSession(),  # type: ignore[arg-type]
            FULL_ACCESS,
            PROMPT_ID,
            ("a.xlsx", xlsx([["草稿列"], ["甲"]])),
            version="draft",
        )


async def test_unreleased_template_suggests_running_the_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    _online(monkeypatch, None)
    with pytest.raises(ApiError, match="可以选「当前草稿」跑"):
        await batch_start.preview_input(FakeSession(), FULL_ACCESS, PROMPT_ID, ("a.xlsx", xlsx([["名称"], ["甲"]])))  # type: ignore[arg-type]


async def test_running_a_release_needs_edit_rights_on_the_releases_own_category(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """模板以「政策」上线后改成了「客户」、没重新上线：任务记在政策名下。只能编辑客户类的人发起的话，
    他看不到、停不了自己刚发起的任务，钱也记到政策那边。"""

    _online(monkeypatch, release(), category="customer")
    customer_only = CategoryAccess(readable=frozenset({"customer"}), editable=frozenset({"customer"}))
    with pytest.raises(PermissionDeniedError):
        await batch_start.preview_input(FakeSession(), customer_only, PROMPT_ID, ("a.xlsx", xlsx([["名称"], ["甲"]])))  # type: ignore[arg-type]
    # 下载上线版空白数据模板同样需要上线版本所属类型的读权限，不能跨类型下载。
    with pytest.raises(PermissionDeniedError):
        await batch_start.input_template(FakeSession(), customer_only, PROMPT_ID)  # type: ignore[arg-type]
    can_read_release = CategoryAccess(readable=frozenset({"customer", "policy"}), editable=frozenset({"customer"}))
    data, _ = await batch_start.input_template(FakeSession(), can_read_release, PROMPT_ID)  # type: ignore[arg-type]
    assert read_sheet(data)[0] == ["名称"]


async def test_preview_and_start_run_from_db_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    added = _online(monkeypatch, release())
    payload = {
        "file_name": "数据库样本-政策市场机会-2条.xlsx",
        "headers": ["名称", "一级行业"],
        "rows": [["甲", "政务"], ["乙", "教育"]],
    }
    summary = await batch_start.preview_rows(FakeSession(), FULL_ACCESS, PROMPT_ID, payload)  # type: ignore[arg-type]
    assert summary["name"] == "数据库样本-政策市场机会-2条.xlsx" and summary["rows"] == 2
    assert added == []
    created = await batch_start.start_run_from_rows(
        FakeSession(),  # type: ignore[arg-type]
        ACTOR,
        FULL_ACCESS,
        {"prompt_id": PROMPT_ID, "version": "release", "thinking": False, "limit": 0},
        payload,
    )
    assert len(added) == 1 and created["source"] == "manual" and created["total_count"] == 2
    headers, rows = read_sheet((storage.run_dir(created["id"]) / "source.xlsx").read_bytes())
    assert headers == ["名称", "一级行业"] and [row["名称"] for row in rows] == ["甲", "乙"]


async def test_start_refuses_a_release_other_than_the_one_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """确认框里是第 2 版，发起时管理员已上线第 3 版（可能换了模型、单价）：回 409，不悄悄跑另一版。"""

    added = _online(monkeypatch, release())
    values = {"prompt_id": PROMPT_ID, "expected_release_no": 2}
    with pytest.raises(ApiError, match="不是同一版") as caught:
        await batch_start.start_run(
            FakeSession(), ACTOR, FULL_ACCESS, values, upload=("a.xlsx", xlsx([["名称"], ["甲"]]))
        )  # type: ignore[arg-type]
    assert caught.value.http_status == 409 and added == []


async def test_start_refuses_a_draft_saved_while_the_file_was_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """检查文件、取码表期间同事保存了草稿（换了码表或模型也会换版本号）：加锁后看到的版本号不同就 409。"""

    added = _online(monkeypatch, None)

    async def get(*_: Any, lock: bool = False, **__: Any) -> Any:
        return template(content="草稿：@【草稿列】", version=6 if lock else 5)

    monkeypatch.setattr(prompt_repo, "get", get)
    values = {"prompt_id": PROMPT_ID, "version": "draft", "expected_draft_version": 5}
    with pytest.raises(ApiError, match="不是同一版") as caught:
        await batch_start.start_run(
            FakeSession(), ACTOR, FULL_ACCESS, values, upload=("a.xlsx", xlsx([["草稿列"], ["甲"]]))
        )  # type: ignore[arg-type]
    assert caught.value.http_status == 409 and added == []
