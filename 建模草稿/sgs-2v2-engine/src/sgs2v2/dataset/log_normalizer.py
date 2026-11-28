"""§7 Log Normalizer：真实原生日志文本 → 规范化行序列。

职责边界（与 §18 对齐，禁止越界）：
    - 只做「文本层」规范化：去 BOM、统一换行、去除行首尾空白、统一引号（“”/""→“”，用于技能名）。
    - 不解析语义，不猜测缺失内容；无法识别的信息一律保留原样并标记，交由 event_parser / state_builder 处理。

日志格式：sgs-native-text/0.1（由用户提供的真实对局文本日志确认）
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import List, Union

LOG_FORMAT = "sgs-native-text/0.1"
PARSER_VERSION = "dataset/0.1.0"

# 全角引号统一为中文引号；半角引号同样归一，便于技能名匹配
_QUOTE_MAP = {
    "\u201c": "\u201c",  # “
    "\u201d": "\u201d",  # ”
    '"': "\u201c",
}

_BOM = "\ufeff"


@dataclass
class NormLine:
    line_no: int          # 原始文件中的 1-based 行号
    raw: str              # 规范化后的文本（已 strip）
    original: str         # 原始文本（未 strip）
    blank: bool = False   # 是否为空行（规范化后为空）


@dataclass
class NormalizedLog:
    source_file: str
    match_id: str
    lines: List[NormLine] = field(default_factory=list)
    log_format: str = LOG_FORMAT
    # 结构头（仅标签格式）：[START]/[SETUP] 的显式声明（阵容/座位/初始体力/起手张数）
    header: dict = field(default_factory=dict)
    # 日志能力声明：区分「格式本身不声明该字段」与「本场缺该字段」（§19/§33）
    capabilities: dict = field(default_factory=dict)

    @property
    def content_lines(self) -> List[NormLine]:
        return [ln for ln in self.lines if not ln.blank]

    def to_dict(self) -> dict:
        return {
            "source_file": self.source_file,
            "match_id": self.match_id,
            "log_format": self.log_format,
            "total_lines": len(self.lines),
            "content_lines": len(self.content_lines),
            "header": self.header,
            "capabilities": self.capabilities,
        }


def _normalize_quotes(s: str) -> str:
    out = []
    for ch in s:
        if ch in ('"',):
            out.append("\u201c")
        else:
            out.append(ch)
    return "".join(out)


def normalize_text(text: str, source_file: Union[str, "os.PathLike[str]"] = "",
                   match_id: str = "") -> NormalizedLog:
    """把原始日志文本规范化为 NormLine 序列。

    不做任何语义猜测；空行（含仅空白）标记 blank=True 但保留，便于行号回溯。
    """
    if text.startswith(_BOM):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    src = os.fspath(source_file) if source_file else ""
    res = NormalizedLog(source_file=src, match_id=match_id or _infer_match_id(src))
    for idx, raw_line in enumerate(text.split("\n"), start=1):
        norm = _normalize_quotes(raw_line).strip()
        res.lines.append(NormLine(line_no=idx, raw=norm, original=raw_line, blank=(norm == "")))
    return res


def _infer_match_id(source_file: str) -> str:
    if not source_file:
        return "unknown"
    base = re.split(r"[\\/]", str(source_file))[-1]
    return re.sub(r"\.[A-Za-z0-9]+$", "", base) or "unknown"


def normalize_file(path: Union[str, "os.PathLike[str]"]) -> NormalizedLog:
    with open(os.fspath(path), "r", encoding="utf-8") as fh:
        text = fh.read()
    return normalize_text(text, source_file=os.fspath(path))


def normalize_file_multi(path: Union[str, "os.PathLike[str]"]) -> List[NormalizedLog]:
    """一个文件 → 一个或多个 NormalizedLog（§18 兼容单场与多场同文件）。

    - sgs-tag-events/0.1（[MATCH NN] 标签格式）：按 [MATCH NN] 切成 N 场，各带独立 match_id 与 header。
    - 其它（sgs-native-text/0.1）：单场，行为与 normalize_file 完全一致。

    检测仅在「文本层」进行（正则匹配行首 [MATCH NN]），不做语义猜测。
    """
    with open(os.fspath(path), "r", encoding="utf-8") as fh:
        text = fh.read()
    from .tag_adapter import is_tag_format, split_tagged_log  # 局部导入避免循环依赖

    if is_tag_format(text):
        pairs = split_tagged_log(text, source_file=os.fspath(path))
        if pairs:
            return [nl for _, nl in pairs]
    return [normalize_text(text, source_file=os.fspath(path))]
