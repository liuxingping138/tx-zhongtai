"""清理基础标签备注里旧的「AI 市场机会失败」说明（一次性数据修复，入口 app.cli.clean_ai_remarks）。

2026-12-07 之前，一条政策有几组市场机会失败时，几组原因用「；」连在一段说明里，而备注各段也用「；」分隔：
重新补市场机会、重新判断类型清旧说明时只去掉第一截，后面「行业/场景：原因」几截永远留在备注里。
现在的说明用「 / 」连（rules.failure_note），这里把存量改成同一写法。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.aitag.domain.rules import NOTE_SEP, OPPORTUNITY_FAILED

# 一组失败原因「一级行业/一级场景：原因」（interpreting._fill_group 的写法）。
GROUP_ERROR = re.compile(r"^[^；：/]+/[^；：/]+：")
# 库里预筛的 PostgreSQL 正则：备注里有一段以「行业/场景：」打头。只有一组的失败说明不含这样的段，用不着改。
SQL_PATTERN = "(^|；)[^；：/]+/[^；：/]+："
_NOTE_START = f"{OPPORTUNITY_FAILED}："


@dataclass(frozen=True)
class Cleanup:
    remark: str
    merged: int  # 接回失败说明里的段数：说明还在，下次重做市场机会能整段去掉
    dropped: int  # 删掉的残段：说明已被清掉、市场机会也已重做完，残段是过时的
    kept: int  # 没动的残段：市场机会还没重做完（排着队或做到一半），等重做完再清

    @property
    def changed(self) -> bool:
        return bool(self.merged or self.dropped)


def clean_remark(remark: str, *, opportunity_done: bool) -> Cleanup:
    parts: list[str] = []
    in_note = False
    merged = dropped = kept = 0
    for part in (remark or "").split(NOTE_SEP):
        if part.startswith(_NOTE_START):
            parts.append(part)
            in_note = True
            continue
        if GROUP_ERROR.match(part):
            if in_note:
                parts[-1] = f"{parts[-1]} / {part}"
                merged += 1
                continue
            if opportunity_done:
                dropped += 1
                continue
            kept += 1
        in_note = False
        parts.append(part)
    return Cleanup(NOTE_SEP.join(parts), merged, dropped, kept)
