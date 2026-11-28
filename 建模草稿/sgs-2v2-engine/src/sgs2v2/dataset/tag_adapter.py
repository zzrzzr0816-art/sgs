"""T1 日志适配层：[MATCH NN] 标签格式 → 每场独立 NormalizedLog（sgs-tag-events/0.1）。

背景（§2 / §4 / §33）：
    用户提供的《十场逐条日志》采用「[MATCH NN][轮次][EVENT NNN] 散文摘要」结构，
    与既有 sgs-native-text/0.1（逐句原子句 + 「第N轮 X的回合」）不兼容：
      - 一个文件内含 10 场对局；_infer_match_id 仅按文件名推断 → 10 场坍缩为 1 个 match_id。
      - 单行 EVENT 正文可能是「一段摘要」（含多个动作与体力跃迁），而非一条原子句。
      - 场次之间以 [MATCH NN][START] 分界，轮次以 [第N轮] / [第X至Y轮] / [开局] 标注。

本适配层只做「结构层」拆分与「声明层」抽取，不做任何语义猜测：
    - 按 [MATCH NN] 切成 N 个独立 NormalizedLog，各自 match_id = "<stem>__m{NN}"。
    - 解析 [START]（A/B 队阵容）与 [SETUP]（座位映射 P1..P4、初始体力、起手手牌数）为 header；
      这些是日志**显式声明**的事实，非推断。
    - EVENT 正文原样保留，交由 event_parser 的 tag 分支做原子事件抽取。

日志能力声明（capabilities，§19/§33）：
    用于区分「该日志格式本身不声明该字段（capability gap）」与「本场缺该字段（MISSING_CONTEXT）」。
    本格式：declares_roster / declares_seat / declares_team / declares_initial_hp /
    declares_hand_count = True；declares_phase = False（正文只标轮次，无摸牌/出牌/弃牌/结束标记）。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Union

from .log_normalizer import NormalizedLog, NormLine

TAG_LOG_FORMAT = "sgs-tag-events/0.1"

_TAG_HEAD = re.compile(r"^\[MATCH\s*(\d+)\]", re.MULTILINE)
_START = re.compile(r"^\[START\]\s*(.*)$")
_SETUP = re.compile(r"^\[SETUP\]\s*(.*)$")
_END = re.compile(r"^\[END\]\s*(.*)$")
_EVENT = re.compile(r"^\[([^\]]+)\]\[EVENT\s*(\d+)\]\s*(.*)$")

_SEAT = re.compile(r"(P\d)\s*=\s*([^\s|]+)")
_TEAM_A = re.compile(r"A队\s*[：:]\s*([^|]+)")
_TEAM_B = re.compile(r"B队\s*[：:]\s*([^|]+)")
_HP_UNIFORM = re.compile(r"初始体力(?:均|统一为)?\s*(\d+)\s*/\s*(\d+)")
_HAND = re.compile(r"起手\s*((?:\d+\s*/\s*)+\d+)\s*张")

# 轮次标签 → 轮次号（仅用于 round 元信息；不表示阶段）
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def cn_to_int(s: str) -> Optional[int]:
    """中文数字/阿拉伯数字 → int；无法解析返回 None（禁止猜测）。"""
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        a, _, b = s.partition("十")
        tens = _CN_DIGITS.get(a, 1) if a else 1
        ones = _CN_DIGITS.get(b, 0) if b else 0
        return tens * 10 + ones
    return _CN_DIGITS.get(s)


def is_tag_format(text: str) -> bool:
    return bool(_TAG_HEAD.search(text))


def decode_round_label(label: str) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """轮次标签 → (round_start, round_end, span)。

    "开局" → (0, 0, 0)；"第一轮" → (1, 1, 0)；"第五至七轮" → (5, 7, 3)。
    无法识别 → (None, None, None)（禁止猜测）。
    """
    lab = (label or "").strip()
    if lab in ("开局", "起始", "START"):
        return 0, 0, 0
    m = re.match(r"^第([一二三四五六七八九十\d]+)至([一二三四五六七八九十\d]+)轮$", lab)
    if m:
        a, b = cn_to_int(m.group(1)), cn_to_int(m.group(2))
        if a is None or b is None:
            return None, None, None
        return a, b, (b - a + 1)
    m = re.match(r"^第([一二三四五六七八九十\d]+)轮$", lab)
    if m:
        a = cn_to_int(m.group(1))
        return (a, a, 0) if a is not None else (None, None, None)
    return None, None, None


@dataclass
class TagMatch:
    """单场标签日志的结构化头（[START] / [SETUP] 的显式声明）。"""
    match_no: int
    match_id: str
    teams: Dict[str, List[str]]
    seats: Dict[str, str]              # P1..P4 → 武将名
    initial_hp: Dict[str, List[int]]   # 武将名 → [当前, 上限]
    initial_hand_count: Dict[str, int]  # 武将名 → 起手张数
    end_result: Optional[str] = None
    declared: Dict[str, bool] = None

    def to_dict(self) -> dict:
        return {
            "match_no": self.match_no,
            "match_id": self.match_id,
            "teams": self.teams,
            "seats": self.seats,
            "initial_hp": self.initial_hp,
            "initial_hand_count": self.initial_hand_count,
            "end_result": self.end_result,
            "declared": self.declared,
        }


def _parse_start(body: str) -> Dict[str, List[str]]:
    teams: Dict[str, List[str]] = {}
    ma = _TEAM_A.search(body)
    mb = _TEAM_B.search(body)
    if ma:
        teams["A"] = [n.strip() for n in re.split(r"[、,，]", ma.group(1)) if n.strip()]
    if mb:
        teams["B"] = [n.strip() for n in re.split(r"[、,，]", mb.group(1)) if n.strip()]
    return teams


def _parse_setup(body: str, teams: Dict[str, List[str]]) -> Tuple[dict, dict, dict]:
    seats: Dict[str, str] = {}
    for pid, name in _SEAT.findall(body):
        seats[pid.upper()] = name
    hp: Dict[str, List[int]] = {}
    mh = _HP_UNIFORM.search(body)
    if mh and seats:
        cur, mx = int(mh.group(1)), int(mh.group(2))
        for name in seats.values():
            hp[name] = [cur, mx]
    hand: Dict[str, int] = {}
    mh2 = _HAND.search(body)
    if mh2 and seats:
        counts = [int(x.strip()) for x in mh2.group(1).split("/")]
        order = sorted(seats.keys())  # P1..P4
        if len(counts) == len(order):
            for pid, n in zip(order, counts):
                hand[seats[pid]] = n
    return seats, hp, hand


def split_tagged_log(text: str, source_file: Union[str, "os.PathLike[str]"] = "") -> List[Tuple[TagMatch, NormalizedLog]]:
    """把标签格式文本按 [MATCH NN] 切成若干场，返回 [(TagMatch, NormalizedLog), ...]。

    每个 NormalizedLog 的 lines 为该场自身的行（行号在该场内部 1-based 重排，便于回溯），
    header 字段承载 TagMatch.to_dict()，capabilities 声明该格式的字段能力。
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    src = os.fspath(source_file) if source_file else ""
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", (re.split(r"[\\/]", src)[-1] or "taglog")) or "taglog"

    # 先做一次全局 quote 归一（与 log_normalizer 保持一致）
    lines = text.split("\n")

    # 定位每场起点
    starts: List[Tuple[int, int]] = []  # (line_index, match_no)
    for i, raw in enumerate(lines):
        m = _TAG_HEAD.match(raw.strip())
        if m and _START.match(raw.strip()[m.end():].strip() or ""):
            starts.append((i, int(m.group(1))))
    # 若某场的 [START] 缺失，退化为「首次出现 [MATCH NN] 的行」为起点
    if not starts:
        for i, raw in enumerate(lines):
            m = _TAG_HEAD.match(raw.strip())
            if m:
                starts.append((i, int(m.group(1))))
    # 去重（同一 match_no 只取首个 START）
    seen = set()
    uniq: List[Tuple[int, int]] = []
    for idx, no in starts:
        if no in seen:
            continue
        seen.add(no)
        uniq.append((idx, no))
    starts = uniq

    out: List[Tuple[TagMatch, NormalizedLog]] = []
    for k, (idx, no) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        chunk = lines[idx:end]
        teams: Dict[str, List[str]] = {}
        seats: Dict[str, str] = {}
        hp: Dict[str, List[int]] = {}
        hand: Dict[str, int] = {}
        end_result: Optional[str] = None
        norm_lines: List[NormLine] = []
        for j, raw in enumerate(chunk, start=1):
            stripped = raw.strip()
            body = _TAG_HEAD.sub("", stripped).strip()
            ms = _START.match(body)
            if ms:
                teams = _parse_start(ms.group(1))
            elif _SETUP.match(body):
                seats, hp, hand = _parse_setup(_SETUP.match(body).group(1), teams)
            else:
                me = _END.match(body)
                if me:
                    end_result = me.group(1).strip() or None
            norm_lines.append(NormLine(line_no=j, raw=stripped, original=raw, blank=(stripped == "")))

        match_id = f"{stem}__m{no:02d}"
        declared = {
            "declares_roster": bool(seats) or bool(teams),
            "declares_seat": bool(seats),
            "declares_team": bool(teams),
            "declares_initial_hp": bool(hp),
            "declares_hand_count": bool(hand),
            "declares_phase": False,
        }
        tm = TagMatch(match_no=no, match_id=match_id, teams=teams, seats=seats,
                      initial_hp=hp, initial_hand_count=hand, end_result=end_result,
                      declared=declared)
        nl = NormalizedLog(source_file=src, match_id=match_id, lines=norm_lines,
                           log_format=TAG_LOG_FORMAT, header=tm.to_dict(),
                           capabilities=declared)
        out.append((tm, nl))
    return out
