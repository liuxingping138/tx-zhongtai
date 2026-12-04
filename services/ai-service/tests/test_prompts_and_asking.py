from __future__ import annotations

from typing import Any

import pytest
from platform_common.errors import ApiError, NotFoundError, PermissionDeniedError

from app.application import asking, audit_emit, test_rows
from app.application import prompts as service
from app.core import storage
from app.core.config import get_settings
from app.domain.categories import FULL_ACCESS, CategoryAccess
from app.domain.models import RUN_SOURCE_SAMPLE
from app.repositories import batch_runs as run_repo
from app.repositories import prompts as repo
from app.repositories import releases as release_repo
from tests.helpers import ACTOR, PROMPT_ID, FakeSession, fake_stream, noop, run, template, xlsx


@pytest.fixture(autouse=True)
def _quiet_audit(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    async def record(_: Any, **kwargs: Any) -> None:
        events.append(kwargs)

    # 模板事件经 audit_emit.audit_template 发出，最终调的是同模块的 enqueue_event。
    monkeypatch.setattr(audit_emit, "enqueue_event", record)
    return events


def _use(monkeypatch: pytest.MonkeyPatch, item: Any) -> None:
    async def get(*_: Any, **__: Any) -> Any:
        return item

    monkeypatch.setattr(repo, "get", get)


async def test_create_validates_and_normalizes_fields(_quiet_audit: list[dict[str, Any]]) -> None:
    session = FakeSession()
    data = await service.create_prompt(
        session,
        ACTOR,
        FULL_ACCESS,
        {"title": " 标题 ", "category": "policy", "content": "内容", "output_fields": "行业| |场景", "model_id": "x"},  # type: ignore[arg-type]
    )
    assert (data["title"], data["output_fields"], data["fields"]) == ("标题", "行业|场景", ["行业", "场景"])
    assert data["created_by_name"] == "测试员" and len(data["id"]) == 32
    assert _quiet_audit[0]["event_type"] == "ai.prompt.created"
    with pytest.raises(ApiError, match="标题不能为空"):
        await service.create_prompt(session, ACTOR, FULL_ACCESS, {"title": "", "category": "policy", "content": "x"})  # type: ignore[arg-type]
    # 提示词可以先空着：新模板先传测试样本、选码表，再照着列名写；试跑和上线时才要求写好。
    draft = await service.create_prompt(
        session,
        ACTOR,
        FULL_ACCESS,
        {"title": "t", "category": "policy", "content": " "},  # type: ignore[arg-type]
    )
    assert draft["content"] == ""


async def test_update_rejects_stale_version_and_records_changed_fields(
    monkeypatch: pytest.MonkeyPatch, _quiet_audit: list[dict[str, Any]]
) -> None:
    item = template()
    _use(monkeypatch, item)
    with pytest.raises(ApiError) as conflict:
        await service.update_prompt(
            FakeSession(),
            ACTOR,
            FULL_ACCESS,
            PROMPT_ID,
            {"title": "新", "category": "policy", "content": "c", "version": 9},
        )  # type: ignore[arg-type]
    assert conflict.value.http_status == 409
    data = await service.update_prompt(
        FakeSession(),
        ACTOR,
        FULL_ACCESS,
        PROMPT_ID,
        {"title": "新标题", "category": "policy", "content": item.content, "version": 1},  # type: ignore[arg-type]
    )
    assert data["version"] == 2 and data["title"] == "新标题"
    assert _quiet_audit[-1]["changes"] == {"fields": ["model_id", "output_fields", "title"]}


async def test_missing_or_malformed_ids_are_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, None)
    with pytest.raises(NotFoundError):
        await service.require(FakeSession(), PROMPT_ID)  # type: ignore[arg-type]
    with pytest.raises(NotFoundError):
        await service.require(FakeSession(), "../../etc")  # type: ignore[arg-type]


async def test_excel_and_code_uploads_are_stored_and_summarized(monkeypatch: pytest.MonkeyPatch) -> None:
    item = template()
    _use(monkeypatch, item)
    data = await service.upload_file(
        FakeSession(),
        ACTOR,
        FULL_ACCESS,
        PROMPT_ID,
        "excel",
        ("C:\\fakepath\\企业.xlsx", xlsx([["名称"], ["甲"], ["乙"]])),  # type: ignore[arg-type]
    )
    assert (data["excel_name"], data["excel_rows"], data["excel_headers"]) == ("企业.xlsx", 2, ["名称"])
    assert storage.prompt_file(PROMPT_ID, "excel").is_file()
    data = await service.upload_file(
        FakeSession(),  # type: ignore[arg-type]
        ACTOR,
        FULL_ACCESS,
        PROMPT_ID,
        "code",
        ("码表.txt", "编码".encode("gbk")),
    )
    assert storage.prompt_file(PROMPT_ID, "code").read_text(encoding="utf-8") == "编码"
    content, name = await service.download_file(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "code")  # type: ignore[arg-type]
    assert (content.decode(), name) == ("编码", "码表.txt")
    with pytest.raises(ApiError, match=r"只支持 \.xlsx"):
        await service.upload_file(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "excel", ("a.xls", b"x"))  # type: ignore[arg-type]
    data = await service.delete_file(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "code")  # type: ignore[arg-type]
    assert data["code_name"] == "" and not storage.prompt_file(PROMPT_ID, "code").exists()
    with pytest.raises(NotFoundError):
        await service.download_file(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "code")  # type: ignore[arg-type]


async def test_code_table_can_be_an_excel_or_csv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Excel 码表转成和系统码表一样的文字：一行一条、Tab 分隔、空行跳过；下载回去是 .txt。"""

    _use(monkeypatch, template())
    book = xlsx([["一级行业", "一级场景", None], ["交通行业", "智慧航空"], [None, None], ["能源行业", "智慧水务", " "]])
    data = await service.upload_file(
        FakeSession(),  # type: ignore[arg-type]
        ACTOR,
        FULL_ACCESS,
        PROMPT_ID,
        "code",
        ("行业场景.xlsx", book),
    )
    assert data["code_name"] == "行业场景.xlsx"
    expected = "一级行业\t一级场景\n交通行业\t智慧航空\n能源行业\t智慧水务"
    assert storage.prompt_file(PROMPT_ID, "code").read_text(encoding="utf-8") == expected
    content, name = await service.download_file(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "code")  # type: ignore[arg-type]
    assert (content.decode(), name) == (expected, "行业场景.txt")

    await service.upload_file(
        FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "code", ("码表.csv", "行业,场景".encode("gbk"))
    )  # type: ignore[arg-type]
    assert storage.prompt_file(PROMPT_ID, "code").read_text(encoding="utf-8") == "行业,场景"
    with pytest.raises(ApiError, match=r"只支持 \.txt、\.csv 或 \.xlsx"):
        await service.upload_file(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "code", ("码表.xls", b"x"))  # type: ignore[arg-type]
    with pytest.raises(ApiError, match="第一个工作表是空的"):
        await service.upload_file(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID, "code", ("空.xlsx", xlsx([[None]])))  # type: ignore[arg-type]


async def test_delete_removes_template_files_and_its_sample_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """样本试跑和历史上线版本的冻结码表目录只属于这个模板：删除模板时一起清理，不留孤儿文件；还在跑的先拦下。"""

    from types import SimpleNamespace

    _use(monkeypatch, template())
    sample = run(id="e" * 32, source=RUN_SOURCE_SAMPLE, status="done")
    rel = SimpleNamespace(id="d" * 32)
    monkeypatch.setattr(repo, "delete", noop)
    monkeypatch.setattr(run_repo, "sample_runs_for_prompt", lambda _session, _prompt_id: _async([sample]))
    monkeypatch.setattr(run_repo, "active_for_prompt", lambda _session, _prompt_id, sources=(): _async(sample))
    monkeypatch.setattr(release_repo, "list_for_prompt", lambda _session, _prompt_id: _async([rel]))
    storage.write_atomic(storage.prompt_file(PROMPT_ID, "code"), b"x")
    storage.write_atomic(storage.run_file(sample.id, "raw"), b"x")
    storage.write_atomic(storage.release_code_file(rel.id), b"rel-code")
    with pytest.raises(ApiError, match="样本试跑还没结束"):
        await service.delete_prompt(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID)  # type: ignore[arg-type]
    assert storage.prompt_dir(PROMPT_ID).exists() and storage.release_dir(rel.id).exists()

    monkeypatch.setattr(run_repo, "active_for_prompt", lambda _session, _prompt_id, sources=(): _async(None))
    await service.delete_prompt(FakeSession(), ACTOR, FULL_ACCESS, PROMPT_ID)  # type: ignore[arg-type]
    assert not storage.prompt_dir(PROMPT_ID).exists()
    assert not storage.run_dir(sample.id).exists()
    assert not storage.release_dir(rel.id).exists()
    # 试跑记录只打删除标记，花的钱仍算在费用账单里。
    assert sample.deleted_at is not None


async def _async(value: Any) -> Any:
    return value


async def test_list_only_queries_readable_categories_and_marks_editable(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[set[str]] = []

    async def items(*_: Any, categories: frozenset[str]) -> list[Any]:
        asked.append(set(categories))
        return [template()]

    monkeypatch.setattr(repo, "list_all", items)
    reader = CategoryAccess(readable=frozenset({"policy", "tender"}), editable=frozenset({"tender"}))
    data = await service.list_prompts(FakeSession(), reader)  # type: ignore[arg-type]
    assert asked == [{"policy", "tender"}]
    assert [(item["title"], item["category_name"], item["editable"]) for item in data] == [("企业行业", "政策", False)]


async def test_editor_gets_one_template_and_hides_unreadable_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    """编辑页只取这一个模板；看不到的类型和不存在一样回 404。"""

    async def get(*_: Any, **__: Any) -> Any:
        return template()

    monkeypatch.setattr(repo, "get", get)
    reader = CategoryAccess(readable=frozenset({"policy"}), editable=frozenset())
    data = await service.get_prompt(FakeSession(), reader, PROMPT_ID)  # type: ignore[arg-type]
    assert (data["id"], data["editable"]) == (PROMPT_ID, False)
    other = CategoryAccess(readable=frozenset({"tender"}), editable=frozenset({"tender"}))
    with pytest.raises(NotFoundError):
        await service.get_prompt(FakeSession(), other, PROMPT_ID)  # type: ignore[arg-type]


def test_category_access_follows_grant_levels() -> None:
    access = CategoryAccess.from_levels({"ai.category.policy": "READ", "ai.category.tender": "FULL"})
    assert (access.readable, access.editable) == (frozenset({"policy", "tender"}), frozenset({"tender"}))
    assert access.options() == [
        {"code": "policy", "name": "政策", "editable": False},
        {"code": "tender", "name": "招投标", "editable": True},
    ]
    with pytest.raises(PermissionDeniedError, match="客户"):
        access.require_read("customer")


def test_category_manage_level_can_edit_without_export() -> None:
    """MANAGE（查看 + 管理、不能导出）和 FULL 一样能改模板；只给导出的不能改。"""

    access = CategoryAccess.from_levels(
        {"ai.category.policy": "MANAGE", "ai.category.customer": "EXPORT", "ai.category.tender": "FULL"}
    )
    assert access.editable == frozenset({"policy", "tender"})
    assert access.readable == frozenset({"policy", "customer", "tender"})


async def test_category_permission_guards_every_template_change(
    monkeypatch: pytest.MonkeyPatch, _quiet_audit: list[dict[str, Any]]
) -> None:
    """只读的类型不能新建、修改、上传、删除、试发；改类型时新旧两个类型都要有编辑权。"""

    _use(monkeypatch, template())
    reader = CategoryAccess(readable=frozenset({"policy"}), editable=frozenset({"tender"}))
    body = {"title": "t", "category": "policy", "content": "c", "version": 1}
    with pytest.raises(PermissionDeniedError):
        await service.create_prompt(FakeSession(), ACTOR, reader, body)  # type: ignore[arg-type]
    with pytest.raises(PermissionDeniedError):
        await service.update_prompt(FakeSession(), ACTOR, reader, PROMPT_ID, {**body, "category": "tender"})  # type: ignore[arg-type]
    with pytest.raises(PermissionDeniedError):
        await service.delete_prompt(FakeSession(), ACTOR, reader, PROMPT_ID)  # type: ignore[arg-type]
    with pytest.raises(PermissionDeniedError):
        await asking.prepare_trial(FakeSession(), reader, content="c", model_id="x", prompt_id=PROMPT_ID)  # type: ignore[arg-type]
    nobody = CategoryAccess(readable=frozenset(), editable=frozenset())
    with pytest.raises(PermissionDeniedError):
        await asking.prepare_trial(FakeSession(), nobody, content="c", model_id="x", prompt_id=None)  # type: ignore[arg-type]
    with pytest.raises(ApiError, match="模板类型"):
        await service.create_prompt(FakeSession(), ACTOR, FULL_ACCESS, {**body, "category": "其他"})  # type: ignore[arg-type]
    assert _quiet_audit == []


def _with_keys(monkeypatch: pytest.MonkeyPatch, ark: str = "", baidu: str = "") -> None:
    monkeypatch.setattr(get_settings(), "ark_api_key", ark)
    monkeypatch.setattr(get_settings(), "baidu_api_key", baidu)


async def test_trial_fills_variables_from_first_row_and_code_table(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_keys(monkeypatch, baidu="k")
    _use(monkeypatch, template(excel_name="a.xlsx", code_name="c.txt"))
    storage.write_atomic(storage.prompt_file(PROMPT_ID, "excel"), xlsx([["名称"], ["甲公司"], ["乙公司"]]))
    storage.write_atomic(storage.prompt_file(PROMPT_ID, "code"), b"A\tB")
    model, prompt = await asking.prepare_trial(
        FakeSession(),
        FULL_ACCESS,
        content="@【名称】/@【上传码表】",
        model_id="baidu-deepseek-v3.2",
        prompt_id=PROMPT_ID,  # type: ignore[arg-type]
    )
    assert (model.id, prompt) == ("baidu-deepseek-v3.2", "甲公司/A\tB")


async def test_unsaved_trial_rejects_sample_vars_and_fills_system_code_table(monkeypatch: pytest.MonkeyPatch) -> None:
    """未保存的新模板含样本列或未选系统码表的 @【上传码表】回 422；只引用系统码表时正常替换。"""

    _with_keys(monkeypatch, baidu="k")

    async def fetch(key: str) -> str:
        assert key == "policy_types"
        return "政策类型名称\n信息化建设类"

    monkeypatch.setattr(asking, "fetch_code_table", fetch)

    with pytest.raises(ApiError, match="先保存并上传测试样本") as err_col:
        await asking.prepare_trial(
            FakeSession(),  # type: ignore[arg-type]
            FULL_ACCESS,
            content="企业：@【名称】",
            model_id="baidu-deepseek-v3.2",
            prompt_id=None,
        )
    assert err_col.value.http_status == 422

    with pytest.raises(ApiError, match="先保存并上传测试样本") as err_code:
        await asking.prepare_trial(
            FakeSession(),  # type: ignore[arg-type]
            FULL_ACCESS,
            content="码表：@【上传码表】",
            model_id="baidu-deepseek-v3.2",
            prompt_id=None,
            code_table=None,
        )
    assert err_code.value.http_status == 422

    model, prompt = await asking.prepare_trial(
        FakeSession(),  # type: ignore[arg-type]
        FULL_ACCESS,
        content="码表：@【上传码表】",
        model_id="baidu-deepseek-v3.2",
        prompt_id=None,
        code_table="policy_types",
    )
    assert (model.id, prompt) == ("baidu-deepseek-v3.2", "码表：政策类型名称\n信息化建设类")


async def test_models_require_configured_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_keys(monkeypatch, ark="k")
    available = {item["id"]: item["available"] for item in await asking.available_models(FakeSession())}  # type: ignore[arg-type]
    assert available["deepseek-v4-flash"] is True and available["baidu-deepseek-v3.2"] is False
    with pytest.raises(ApiError) as missing:
        await asking.resolve_model(FakeSession(), "baidu-deepseek-v3.2")  # type: ignore[arg-type]
    assert missing.value.http_status == 503
    with pytest.raises(ApiError, match="未知模型"):
        await asking.resolve_model(FakeSession(), "nope")  # type: ignore[arg-type]


async def test_stream_answer_echoes_prompt_then_model_events_then_done(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_keys(monkeypatch, ark="k")
    monkeypatch.setattr(asking, "stream_responses", fake_stream([{"text": "答"}, {"response_id": "r1"}]))
    model, message = await asking.resolve_model(FakeSession(), "deepseek-v4-flash"), "问"  # type: ignore[arg-type]
    chunks = [chunk async for chunk in asking.stream_answer(model, message, thinking=False, trial_fields=[])]
    assert chunks[0] == 'data: {"prompt": "问"}\n\n'
    assert chunks[1].startswith('data: {"model": {"id": "deepseek-v4-flash"')
    assert chunks[2:] == ['data: {"text": "答"}\n\n', 'data: {"response_id": "r1"}\n\n', "data: [DONE]\n\n"]


async def test_cut_off_answers_are_billed_by_estimate_in_the_background(monkeypatch: pytest.MonkeyPatch) -> None:
    """用户中途停止、关掉页面：厂商照收读进去的提示词和写出来的部分。没等到用量就按字数估，另起任务记。"""

    import asyncio

    _with_keys(monkeypatch, ark="k")
    events = [{"reasoning": "想" * 10}, {"text": "答" * 20}, {"text": "还没完"}]
    monkeypatch.setattr(asking, "stream_responses", fake_stream(events))
    model, message = await asking.resolve_model(FakeSession(), "deepseek-v4-flash"), "问" * 100  # type: ignore[arg-type]
    recorded: list[Any] = []

    async def record(tally: Any) -> None:
        recorded.append(tally)

    stream = asking.stream_answer(model, message, thinking=False, on_done=record)
    async for chunk in stream:
        if "答" in chunk:
            break
    await stream.aclose()
    await asyncio.sleep(0)
    assert len(recorded) == 1 and recorded[0].estimated
    assert recorded[0].usage == {"input_tokens": 60, "output_tokens": 18}

    # 报错的调用（没吐出任何字）不收钱，断开也不估。
    monkeypatch.setattr(asking, "stream_responses", fake_stream([{"error": "密钥错误"}, {"text": "x"}]))
    stream = asking.stream_answer(model, message, thinking=False, on_done=record)
    async for chunk in stream:
        if "密钥" in chunk:
            break
    await stream.aclose()
    await asyncio.sleep(0)
    assert len(recorded) == 1

    # 吐出部分回答后上游超时/截断（无 usage）：必须按字数估算计费，不能记成 0 元。
    monkeypatch.setattr(
        asking, "stream_responses", fake_stream([{"text": "答" * 20}, {"error": "模型接口响应超时", "retryable": True}])
    )
    _ = [chunk async for chunk in asking.stream_answer(model, message, thinking=False, on_done=record)]
    assert len(recorded) == 2 and recorded[1].estimated
    assert recorded[1].usage == {"input_tokens": 60, "output_tokens": 12}

    # 回显提示词时就断开（还没把请求发给厂商）：不估、不记钱。
    stream = asking.stream_answer(model, message, thinking=False, trial_fields=[], on_done=record)
    async for _chunk in stream:
        break
    await stream.aclose()
    await asyncio.sleep(0)
    assert len(recorded) == 2

    # 已被接收（2xx）、第一个字前就超时：厂商已读进提示词，按字数估输入，不记成 0 元。
    monkeypatch.setattr(
        asking, "stream_responses", fake_stream([{"error": "模型接口响应超时", "retryable": True, "accepted": True}])
    )
    _ = [chunk async for chunk in asking.stream_answer(model, message, thinking=False, on_done=record)]
    assert len(recorded) == 3 and recorded[2].usage == {"input_tokens": 60, "output_tokens": 0}


async def test_trial_can_pick_any_row_of_the_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_keys(monkeypatch, baidu="k")
    _use(monkeypatch, template(excel_name="a.xlsx"))
    storage.write_atomic(storage.prompt_file(PROMPT_ID, "excel"), xlsx([["名称"], ["甲公司"], ["乙公司"]]))
    ask = {"content": "@【名称】", "model_id": "baidu-deepseek-v3.2", "prompt_id": PROMPT_ID}
    _, prompt = await asking.prepare_trial(FakeSession(), FULL_ACCESS, row=1, **ask)  # type: ignore[arg-type]
    assert prompt == "乙公司"
    with pytest.raises(ApiError, match="只有 2 行，没有第 3 行"):
        await asking.prepare_trial(FakeSession(), FULL_ACCESS, row=2, **ask)  # type: ignore[arg-type]


async def test_trial_answer_is_parsed_by_the_output_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """试发答完按输出字段解析，和批量任务同一套规则：页面不用自己猜这一行能不能解析。"""

    _with_keys(monkeypatch, ark="k")
    model, message = await asking.resolve_model(FakeSession(), "deepseek-v4-flash"), "问"  # type: ignore[arg-type]
    answers = {
        '[{"行业": "制造"}]': 'data: {"parsed": [{"行业": "制造"}]}\n\n',
        "说不清": 'data: {"parsed": null}\n\n',
    }
    for text, parsed in answers.items():
        monkeypatch.setattr(asking, "stream_responses", fake_stream([{"text": text}]))
        chunks = [chunk async for chunk in asking.stream_answer(model, message, thinking=False, trial_fields=["行业"])]
        assert chunks[-2:] == [parsed, "data: [DONE]\n\n"]
    # 出错的回答没有解析的意义；不传输出字段，也不解析。
    monkeypatch.setattr(asking, "stream_responses", fake_stream([{"text": "半"}, {"error": "超时"}]))
    chunks = [chunk async for chunk in asking.stream_answer(model, message, thinking=False, trial_fields=["行业"])]
    assert not any('"parsed"' in chunk for chunk in chunks)
    monkeypatch.setattr(asking, "stream_responses", fake_stream([{"text": '[{"行业": "制造"}]'}]))
    chunks = [chunk async for chunk in asking.stream_answer(model, message, thinking=False)]
    assert not any('"parsed"' in chunk or '"prompt"' in chunk for chunk in chunks)


async def test_test_rows_give_the_head_of_each_cell_and_its_length(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, template(excel_name="a.xlsx", excel_rows=2))
    storage.write_atomic(
        storage.prompt_file(PROMPT_ID, "excel"), xlsx([["名称", "正文"], ["甲", "长" * 500], ["乙", ""]])
    )
    data = await test_rows.preview(FakeSession(), FULL_ACCESS, PROMPT_ID)  # type: ignore[arg-type]
    assert (data["headers"], data["total"]) == (["名称", "正文"], 2)
    first, second = data["rows"]
    assert (first["row"], first["values"]["正文"], first["lengths"]["正文"]) == (1, "长" * 200, 500)
    assert second["values"] == {"名称": "乙", "正文": ""}
    _use(monkeypatch, template(excel_name=""))
    assert await test_rows.preview(FakeSession(), FULL_ACCESS, PROMPT_ID) == {"headers": [], "total": 0, "rows": []}  # type: ignore[arg-type]


async def test_trial_uses_the_code_table_chosen_on_the_page_even_before_saving(monkeypatch: pytest.MonkeyPatch) -> None:
    """改了码表没保存就试发：右栏写着「码表全文整份放进去」，原来后端按存着的设置换成空串。"""

    _with_keys(monkeypatch, baidu="k")
    _use(monkeypatch, template(content="问：@【上传码表】", code_table="", excel_name="a.xlsx"))
    storage.write_atomic(storage.prompt_file(PROMPT_ID, "excel"), xlsx([["名称"], ["甲公司"]]))
    fetched: list[str] = []

    async def fetch(name: str) -> str:
        fetched.append(name)
        return "政策类型码表全文"

    monkeypatch.setattr(service, "fetch_code_table", fetch)
    ask = {"content": "问：@【上传码表】", "model_id": "baidu-deepseek-v3.2", "prompt_id": PROMPT_ID}
    _, prompt = await asking.prepare_trial(FakeSession(), FULL_ACCESS, code_table="policy_types", **ask)  # type: ignore[arg-type]
    assert prompt == "问：政策类型码表全文" and fetched == ["policy_types"]
    # 不传就按模板存的：没选码表。原来替换成空串照样问，模型拿不到码表瞎答；现在发之前拦下。
    with pytest.raises(ApiError, match="码表是空的"):
        await asking.prepare_trial(FakeSession(), FULL_ACCESS, **ask)  # type: ignore[arg-type]

    async def blank(_name: str) -> str:
        return "  \n"

    monkeypatch.setattr(service, "fetch_code_table", blank)
    with pytest.raises(ApiError, match="码表是空的"):
        await asking.prepare_trial(FakeSession(), FULL_ACCESS, code_table="policy_types", **ask)  # type: ignore[arg-type]
    with pytest.raises(ApiError, match="码表是空的"):
        service.require_code("问：@【上传码表】", None)
    service.require_code("问：@【名称】", None)  # 没引用码表的不管


async def test_replacing_a_code_table_puts_the_old_file_back_when_saving_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """替换已有码表时提交失败：库里还是旧文件名和摘要，盘上也得是旧内容，不然之后上线冻结的是对不上的码表。"""

    item = template()
    _use(monkeypatch, item)
    storage.write_atomic(storage.prompt_file(PROMPT_ID, "code"), "旧码表".encode())

    class Failing(FakeSession):
        async def commit(self) -> None:
            raise RuntimeError("库断了")

    with pytest.raises(RuntimeError):
        await service.upload_file(Failing(), ACTOR, FULL_ACCESS, PROMPT_ID, "code", ("新.txt", "新码表".encode()))  # type: ignore[arg-type]
    folder = storage.prompt_file(PROMPT_ID, "code").parent
    assert storage.prompt_file(PROMPT_ID, "code").read_text(encoding="utf-8") == "旧码表"
    assert not list(folder.glob("*.bak"))
