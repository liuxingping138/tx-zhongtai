"""提示词变量替换与模型返回解析，规则与旧系统 batch_runner 一致。

模板里写 @【列名】引用 Excel 当前行的值，@【上传码表】替换为整段码表文本；
模型按要求返回 [{字段: 值}, ...]，按「新增输出字段」逐条抽取，一个提问可以对应多条结果。
"""

from __future__ import annotations

import json
import re

CODE_TABLE_FIELD = "上传码表"
_VAR_RE = re.compile(r"@【([^】]+)】")
_JSON_START = re.compile(r"[\[{]")
_OBJECT_ARRAY_START = re.compile(r"\[\s*\{")
_THINK_OPEN = re.compile(r"<think>", re.IGNORECASE)
_THINK_CLOSE = re.compile(r"</think>", re.IGNORECASE)
_FENCE = "```"
_MYID_BASE = 1_000_000


def build_myid(index: int) -> str:
    """按 Excel 数据行序号生成行号：a1000001 起，与旧系统产物一致，便于和历史结果对照。"""

    return f"a{index + 1 + _MYID_BASE}"


def split_fields(output_fields: str) -> list[str]:
    return [item.strip() for item in (output_fields or "").split("|") if item.strip()]


def template_variables(content: str) -> list[str]:
    return [match.strip() for match in _VAR_RE.findall(content or "")]


def fill_template(content: str, row: dict[str, str], code_text: str = "") -> str:
    """Excel 里没有的列保留 @【列名】原样，方便一眼看出写错了列名。"""

    def replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key == CODE_TABLE_FIELD:
            return code_text
        if key in row:
            return row[key]
        return match.group(0)

    return _VAR_RE.sub(replace, content or "")


def _strip_think(text: str) -> str:
    """去掉 <think>…</think>（不区分大小写，最短匹配）。

    原来用正则 `<think>[\\s\\S]*?</think>`：几千个 <think> 而没有结尾时，每个开头都扫到末尾，
    耗时按平方增长，卡住 ai-worker 的事件循环。没有结尾时后面的开头也不会有结尾，直接停。
    """

    pieces: list[str] = []
    position = 0
    while opening := _THINK_OPEN.search(text, position):
        closing = _THINK_CLOSE.search(text, opening.end())
        if closing is None:
            break
        pieces.append(text[position : opening.start()])
        position = closing.end()
    pieces.append(text[position:])
    return "".join(pieces)


def _fenced_blocks(text: str) -> list[str]:
    """Markdown 代码块内容（可带 json 标记），按出现顺序。

    原来用正则 ```` ```(?:json)?\\s*([\\s\\S]*?)``` ````：开头后跟一长串空白而没有结尾时，
    `\\s*` 逐个回退、每次都扫到末尾，耗时按平方增长。
    """

    blocks: list[str] = []
    position = 0
    while (start := text.find(_FENCE, position)) >= 0:
        body = start + len(_FENCE)
        if text[body : body + 4].lower() == "json":
            body += 4
        end = text.find(_FENCE, body)
        if end < 0:
            break
        blocks.append(text[body:end].lstrip())
        position = end + len(_FENCE)
    return blocks


def _clean_json(group: str) -> str:
    # 模型常输出 LaTeX 或未转义的反斜杠：多重反斜杠降一级，非法单反斜杠补成合法转义。
    group = group.replace("\\\\\\\\", "\\\\")
    return re.sub(r'(?<!\\)\\(?!["\\/bfnrtu])', r"\\\\", group)


def _json_candidates(text: str) -> list[object]:
    """从任意位置起逐段尝试解码 JSON，模型在前后加说明、代码块围栏或思考过程都不影响。

    遇到损坏或截断的 JSON 对象数组（`[{...`）时不再步入内部捡出第一条 `{...}`，避免静默丢弃第 2..N 条。
    """

    decoder = json.JSONDecoder()
    for source in (text, _clean_json(text)):
        found: list[object] = []
        broken_array = False
        position = 0
        while match := _JSON_START.search(source, position):
            try:
                value, end = decoder.raw_decode(source, match.start())
            except RecursionError:
                # 嵌套几千层的括号：解码器递归超限。原来不捕获，整批任务记失败、这一行的费用也没记上。
                # 再往后逐个位置重试每次都要递归到上限，直接放弃这一段。
                break
            except json.JSONDecodeError:
                if _OBJECT_ARRAY_START.match(source, match.start()):
                    broken_array = True
                    break
                position = match.start() + 1
                continue
            found.append(value)
            position = end
        if found and not broken_array:
            return found
    return []


def _entries(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        return [value]
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def parse_fields(text: str, fields: list[str]) -> list[dict[str, str]] | None:
    """解析不出任何一个输出字段时返回 None，由调用方判定为「返回格式不对」。

    优先忽略 <think> 思考段里的示例，优先读取 Markdown JSON 代码块（如有多段取最后一段含目标字段的块），
    再退回到正文中第一段含输出字段的 [{...}] 或单个 {...}。
    """

    if not text or not fields:
        return None
    visible = _strip_think(text).strip()
    fenced = list(reversed(_fenced_blocks(visible))) if visible else []
    sources = [*fenced, visible, text] if visible else [text]
    seen_sources: set[str] = set()
    for chunk in sources:
        if not chunk or chunk in seen_sources:
            continue
        seen_sources.add(chunk)
        for value in _json_candidates(chunk):
            entries = [entry for entry in _entries(value) if any(name in entry for name in fields)]
            if entries:
                return [
                    {name: "" if entry.get(name) is None else str(entry.get(name)) for name in fields}
                    for entry in entries
                ]
    return None


def extract_fields(text: str, fields: list[str]) -> list[dict[str, str]]:
    """解析不到时返回一条全空的结果，保证这一行仍出现在结果表里。"""

    return parse_fields(text, fields) or [dict.fromkeys(fields, "")]
