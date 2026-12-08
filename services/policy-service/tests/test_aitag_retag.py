"""重新打标的请求规则和批量改解读数据状态。仓储和审计用替身；整条重打流程在集成测试里。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from platform_common.errors import ApiError, NotFoundError

from app.aitag.api.ai_tagging import RetagBody
from app.aitag.application import retag
from app.aitag.domain.rules import OPPORTUNITY_FAILED, drop_notes, failure_note
from app.aitag.repositories import source
from app.policy.application import interpretation_status

ACTOR = SimpleNamespace(id="u1", name="管理员")
EARLIER = datetime(2026, 10, 22, 9, tzinfo=UTC)


def test_drop_notes_keeps_other_remarks() -> None:
    remark = "人工备注；AI 解读失败：限流；AI 市场机会失败：超时"
    assert drop_notes(remark, ("AI 解读失败", "AI 市场机会失败")) == "人工备注"
    assert drop_notes(remark, ("AI 市场机会失败",)) == "人工备注；AI 解读失败：限流"
    assert drop_notes("", ("AI 解读失败",)) == ""


def test_failure_note_with_several_errors_is_dropped_whole() -> None:
    """几组的失败原因拼在一段里：原来用「；」拼，重新补机会时只去掉第一截，后面几截永远留在备注里。"""

    errors = ["信息技术/智慧政务：返回格式不对；缺字段", "交通运输/智慧交通：没有返回"]
    note = failure_note(OPPORTUNITY_FAILED, " / ".join(errors))
    remark = f"人工备注；{note}"
    assert drop_notes(remark, (OPPORTUNITY_FAILED,)) == "人工备注"
    assert len(failure_note(OPPORTUNITY_FAILED, "x" * 500)) == len(OPPORTUNITY_FAILED) + 1 + 200


def _tag(**values: Any) -> SimpleNamespace:
    base = {
        "id": uuid.uuid4(),
        "source_content_id": "c1",
        "need_interpret": "是",
        "interpreted_at": EARLIER,
        "opportunity_at": EARLIER,
        "type_retag_at": None,
        "answer_retag_at": None,
        "remark": "AI 解读失败：限流",
        "version": 1,
        "updated_at": EARLIER,
    }
    return SimpleNamespace(**(base | values))


@pytest.fixture
def tags(monkeypatch: pytest.MonkeyPatch) -> dict[uuid.UUID, Any]:
    store: dict[uuid.UUID, Any] = {}

    async def by_ids(_session: Any, ids: list[uuid.UUID]) -> dict[uuid.UUID, Any]:
        return {item_id: store[item_id] for item_id in ids if item_id in store}

    async def no_rows(_session: Any, _ids: list[str]) -> dict[str, list[Any]]:
        return {}

    monkeypatch.setattr(retag.repo, "base_tags_by_ids", by_ids)
    monkeypatch.setattr(retag.repo, "ai_interpretations", no_rows)
    monkeypatch.setattr(retag, "enqueue_event", AsyncMock())
    return store


async def test_retag_puts_policies_back_on_the_right_task(tags: dict[uuid.UUID, Any]) -> None:
    ok, manual, not_needed = _tag(), _tag(source_content_id=None), _tag(need_interpret="否")
    tags.update({item.id: item for item in (ok, manual, not_needed)})
    out = await retag.request(None, ACTOR, [ok.id, manual.id, not_needed.id, uuid.uuid4()], "interpret")  # type: ignore[arg-type]
    assert (out["task"], out["queued"]) == ("政策解读", 1)
    assert {item["reason"][:6] for item in out["skipped"]} == {"手工录入或导", "「是否解读」", "政策已被删除"}
    # 回到解读待办，市场机会也要重做；旧的失败说明去掉；不改更新时间（不算人工改过），版本号加一。
    assert (ok.interpreted_at, ok.opportunity_at, ok.remark, ok.version, ok.updated_at) == (None, None, "", 2, EARLIER)
    assert manual.version == 1 and not_needed.interpreted_at == EARLIER


async def test_type_and_opportunity_retags(tags: dict[uuid.UUID, Any]) -> None:
    typed, fresh = _tag(), _tag(interpreted_at=None, opportunity_at=None)
    tags.update({typed.id: typed, fresh.id: fresh})
    await retag.request(None, ACTOR, [typed.id], "type")  # type: ignore[arg-type]
    assert typed.type_retag_at is not None and typed.interpreted_at == EARLIER
    out = await retag.request(None, ACTOR, [typed.id, fresh.id], "opportunity")  # type: ignore[arg-type]
    assert out["queued"] == 1 and out["skipped"][0]["reason"] == "还没解读，先重新解读"
    assert typed.opportunity_at is None and typed.interpreted_at == EARLIER
    with pytest.raises(ApiError, match="不认识的打标步骤"):
        await retag.request(None, ACTOR, [typed.id], "nope")  # type: ignore[arg-type]
    # 新增场景找相似、补描述不是单条政策的重打步骤：必须报 422 而非 KeyError，且不误清 opportunity_at。
    typed.opportunity_at = EARLIER
    version_before = typed.version
    for non_policy_step in ("scenario", "enrich"):
        with pytest.raises(ApiError, match="不认识的打标步骤"):
            await retag.request(None, ACTOR, [typed.id], non_policy_step)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            RetagBody(ids=[typed.id], step=non_policy_step)  # type: ignore[arg-type]
    assert typed.opportunity_at == EARLIER and typed.version == version_before


async def test_reasking_opportunities_clears_them_on_untouched_rows_only(
    tags: dict[uuid.UUID, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """市场机会那一步只问空着的组：重新补时不清空没人改过的行，就会把这些政策全部跳过。"""

    def row(status: str = "待验证", updated: datetime = EARLIER) -> SimpleNamespace:
        return SimpleNamespace(
            data_status=status,
            tagged_at=EARLIER,
            updated_at=updated,
            source_content_id="c1",
            market_opportunity="旧机会",
            version=1,
        )

    ai_row, edited, verified = row(), row(updated=datetime(2026, 10, 23, tzinfo=UTC)), row("人工验证")
    asked: list[list[str]] = []

    async def grouped(_session: Any, ids: list[str]) -> dict[str, list[Any]]:
        asked.append(ids)
        return {"c1": [ai_row, edited, verified]}

    monkeypatch.setattr(retag.repo, "ai_interpretations", grouped)
    reread, tag = _tag(), _tag()
    tags.update({reread.id: reread, tag.id: tag})
    await retag.request(None, ACTOR, [reread.id], "interpret")  # type: ignore[arg-type]
    assert asked == [] and ai_row.market_opportunity == "旧机会"  # 重新解读会整行重写，不用这里清
    await retag.request(None, ACTOR, [tag.id], "opportunity")  # type: ignore[arg-type]
    assert asked == [["c1"]]
    assert (ai_row.market_opportunity, ai_row.version, ai_row.updated_at) == ("", 2, EARLIER)
    assert edited.market_opportunity == verified.market_opportunity == "旧机会"
    assert edited.version == verified.version == 1


async def test_asking_to_rejudge_types_clears_the_old_failure_and_keeps_the_place_in_the_queue(
    tags: dict[uuid.UUID, Any],
) -> None:
    from app.aitag.domain.rules import DUPLICATE_NOTE, MISSING_NOTE
    from app.policy.domain.fields import AI_NOTE_TYPE_FAILED, AI_NOTE_TYPE_UNKNOWN, ai_status

    failed = _tag(remark=f"人工备注；{AI_NOTE_TYPE_FAILED}：超时；{AI_NOTE_TYPE_UNKNOWN}：数字经济；{MISSING_NOTE}")
    copied = _tag(remark=f"{DUPLICATE_NOTE}（源政策ID c1）")
    tags.update({failed.id: failed, copied.id: copied})
    out = await retag.request(None, ACTOR, [failed.id, copied.id], "type")  # type: ignore[arg-type]
    assert out["queued"] == 2
    # 失败说明当场去掉，列表上马上是「等待重新判断类型」，人写的备注留着。
    assert (failed.remark, copied.remark) == ("人工备注", "")
    assert (failed.version, copied.version) == (2, 2)
    status = ai_status(
        remark=failed.remark,
        source_content_id=failed.source_content_id,
        need_interpret=failed.need_interpret,
        type_retag_at=failed.type_retag_at,
        interpreted_at=failed.interpreted_at,
        opportunity_at=failed.opportunity_at,
    )
    assert status == "等待重新判断类型"

    # 再点一次：还在原来的位置，没有要改的也不加版本号。
    queued_at = failed.type_retag_at
    again = await retag.request(None, ACTOR, [failed.id], "type")  # type: ignore[arg-type]
    assert again["queued"] == 1 and failed.type_retag_at == queued_at and failed.version == 2


def test_read_by_ids_keeps_the_requested_order(monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list[tuple[str, list[str]]] = []

    class Cursor:
        def execute(self, sql: str, params: list[str]) -> None:
            executed.append((sql, params))

        def fetchall(self) -> list[dict[str, Any]]:
            return [{"content_id": "b"}, {"content_id": "a"}]

        def __enter__(self) -> Cursor:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    class Connection:
        def cursor(self) -> Cursor:
            return Cursor()

        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    from app.common import policy_source

    monkeypatch.setattr(policy_source, "mysql_connect", lambda _db: Connection())
    rows = source.read_by_ids(["a", "gone", "b"])
    assert [row["content_id"] for row in rows] == ["a", "b"]
    assert "WHERE content_id IN (%s, %s, %s)" in executed[0][0] and "collect_date" in executed[0][0]


async def test_batch_data_status(monkeypatch: pytest.MonkeyPatch) -> None:
    pending = SimpleNamespace(id=uuid.uuid4(), record_id="r1", data_status="待验证", version=1, updated_at=EARLIER)
    done = SimpleNamespace(id=uuid.uuid4(), record_id="r2", data_status="人工验证", version=3, updated_at=EARLIER)
    rows = [pending, done]
    events = AsyncMock()

    async def locked(_session: Any, ids: list[uuid.UUID]) -> list[Any]:
        return [row for row in rows if row.id in ids]

    monkeypatch.setattr(interpretation_status.repo, "get_many_for_update", locked)
    monkeypatch.setattr(interpretation_status, "enqueue_event", events)
    out = await interpretation_status.set_data_status(None, ACTOR, [pending.id, done.id], "人工验证")  # type: ignore[arg-type]
    assert out == {"updated": 1, "unchanged": 1}
    assert (pending.data_status, pending.version, pending.updated_by_name) == ("人工验证", 2, "管理员")
    assert done.version == 3 and events.await_args.kwargs["event_type"] == "policy.interpretation.status_changed"
    with pytest.raises(ApiError, match="数据状态只能是"):
        await interpretation_status.set_data_status(None, ACTOR, [pending.id], "已作废")  # type: ignore[arg-type]
    with pytest.raises(NotFoundError):
        await interpretation_status.set_data_status(None, ACTOR, [pending.id, uuid.uuid4()], "待验证")  # type: ignore[arg-type]


def test_ai_status_filter_finds_failures_and_queues() -> None:
    from sqlalchemy.dialects import postgresql

    from app.policy.domain.fields import AI_STATUS_CHOICES
    from app.policy.repositories import base_tags

    assert set(base_tags.AI_STATUS) == set(AI_STATUS_CHOICES)
    (failed,) = base_tags._conditions({"ai_status": ["类型判断失败", "解读失败"]})
    sql = str(failed.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "AI 类型判断失败%" in sql and "%；AI 解读失败%" in sql and "AI 没有判断出政策类型%" in sql
    # 已经排进重新判断的不算类型判断失败，和「打标状态」列一致。
    assert "type_retag_at IS NULL" in sql
    assert base_tags._conditions({"ai_status": []}) == []
    with pytest.raises(KeyError):
        base_tags._conditions({"ai_status": ["不存在"]})


def test_ai_status_column_uses_the_filter_rules_failures_first() -> None:
    """列表「打标状态」列和筛选同一套条件：同时符合时先报失败、再报排队；手工录入的行为空。"""

    from app.policy.domain.fields import AI_NOTE_INTERPRET_FAILED, AI_NOTE_TYPE_UNKNOWN, ai_status

    now = datetime.now(UTC)
    ai = {"source_content_id": "c1", "need_interpret": "是", "type_retag_at": None, "remark": ""}

    def status(**overrides: Any) -> str:
        return ai_status(**{**ai, "interpreted_at": now, "opportunity_at": now, **overrides})

    assert status() == "已完成"
    assert status(source_content_id=None) == ""
    assert status(interpreted_at=None, opportunity_at=None) == "待解读"
    assert status(need_interpret="否", interpreted_at=None, opportunity_at=None) == "已完成"
    assert status(opportunity_at=None) == "待补市场机会"
    assert status(type_retag_at=now, interpreted_at=None) == "等待重新判断类型"
    assert status(remark=f"人工备注；{AI_NOTE_INTERPRET_FAILED}：超时", interpreted_at=None) == "解读失败"
    assert status(remark=f"{AI_NOTE_TYPE_UNKNOWN}：数字经济；{AI_NOTE_INTERPRET_FAILED}：超时") == "类型判断失败"
    # 申请重新判断之前留下的失败说明：排着队就显示排队，不再显示失败。
    assert status(remark=f"{AI_NOTE_TYPE_UNKNOWN}：数字经济", type_retag_at=now) == "等待重新判断类型"


async def test_retag_accepts_interpretation_ids_and_resolves_parent_base_tags(
    tags: dict[uuid.UUID, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    tag = _tag(source_content_id="src_100")
    interp_ok = SimpleNamespace(id=uuid.uuid4(), source_content_id="src_100")
    interp_manual = SimpleNamespace(id=uuid.uuid4(), source_content_id="")
    interps = {interp_ok.id: interp_ok, interp_manual.id: interp_manual}

    async def interps_by_ids(_session: Any, ids: list[uuid.UUID]) -> dict[uuid.UUID, Any]:
        return {uid: interps[uid] for uid in ids if uid in interps}

    async def by_source_ids(_session: Any, source_ids: list[str]) -> list[Any]:
        return [tag] if "src_100" in source_ids else []

    monkeypatch.setattr(retag.repo, "interpretations_by_ids", interps_by_ids)
    monkeypatch.setattr(retag.repo, "base_tags_by_source_ids", by_source_ids)
    fake_session = SimpleNamespace()
    out = await retag.request(fake_session, ACTOR, [interp_ok.id, interp_manual.id], "interpret")  # type: ignore[arg-type]  # 测试用替身替代 AsyncSession
    assert out["queued"] == 1
    assert out["skipped"] == [{"reason": "手工录入或导入的政策没有源政策，不能重新打标", "count": 1}]
    assert tag.interpreted_at is None and tag.opportunity_at is None


async def test_answer_retags_record_when_old_answers_stop_being_reusable(tags: dict[uuid.UUID, Any]) -> None:
    """重新解读 / 补市场机会记下请求时间，之后的批次不沿用这之前的失败批次答好的行。
    还在解读待办里的也记：它可能正在某一批里跑着，用的是改模板前的版本，那批答完不该写回。"""

    done, waiting = _tag(), _tag(interpreted_at=None, opportunity_at=None, remark="")
    tags.update({done.id: done, waiting.id: waiting})
    await retag.request(None, ACTOR, [done.id, waiting.id], "interpret")  # type: ignore[arg-type]
    assert done.answer_retag_at is not None and waiting.answer_retag_at is not None

    again = _tag(opportunity_at=None)
    tags[again.id] = again
    await retag.request(None, ACTOR, [again.id], "opportunity")  # type: ignore[arg-type]
    assert again.answer_retag_at is not None  # 市场机会每次都清空已写的答案，每次都记

    typed = _tag()
    tags[typed.id] = typed
    await retag.request(None, ACTOR, [typed.id], "type")  # type: ignore[arg-type]
    assert typed.answer_retag_at is None  # 类型重判整批不沿用（reuse=False），不靠它


async def test_retag_records_orphaned_interpretation_with_deleted_base_tag_in_skipped(
    tags: dict[uuid.UUID, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """解读行有 source_content_id 但对应基础标签已被删除时，不能静默丢弃，应计入 skipped。"""

    orphan = SimpleNamespace(id=uuid.uuid4(), source_content_id="src_deleted")

    async def interps_by_ids(_session: Any, ids: list[uuid.UUID]) -> dict[uuid.UUID, Any]:
        return {orphan.id: orphan} if orphan.id in ids else {}

    async def by_source_ids(_session: Any, _source_ids: list[str]) -> list[Any]:
        return []

    monkeypatch.setattr(retag.repo, "interpretations_by_ids", interps_by_ids)
    monkeypatch.setattr(retag.repo, "base_tags_by_source_ids", by_source_ids)
    out = await retag.request(SimpleNamespace(), ACTOR, [orphan.id], "interpret")  # type: ignore[arg-type]
    assert out["queued"] == 0
    assert out["skipped"] == [{"reason": "基础标签已删除", "count": 1}]
