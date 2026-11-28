"""§6 / §7 Event Parser：规范化日志行 → 类型化 Event Stream（sgs-decision/0.1）。

设计原则（对齐 §4 / §33）：
    - 逐行严格匹配已知句式；未命中任何句式 → UNPARSED 事件（保留原文），绝不猜测。
    - 每个事件保留 line_no / source_line / parse_confidence，便于回溯与人工复核。
    - Event Parser 是 §28-P2 的真实缺口：现有 决策引擎/records.py 仅覆盖 2 条句式，
      本模块扩展为覆盖真实对局日志（sgs-native-text/0.1）的 17 类句式。

本模块只做「行 → 事件」，不做状态重建（交 state_builder）与决策点检测（交 decision_detector）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .log_normalizer import NormalizedLog, PARSER_VERSION

CARD_INNER = r"[^【】]+"
_CARD_TOKEN = re.compile(r"【(" + CARD_INNER + r")】")
_SUIT_RANK = re.compile(r"^(.*?)([♠♥♣♦])(A|10|[2-9]|J|Q|K)$")

# 句式表：顺序敏感（先具体后一般）。
# 关键：含「弃置/展示/从X堆获得」等修饰的句式必须排在裸「装备/使用」之前，
# 否则非贪婪前缀 (.+?) 会把「极孙尚香弃置装备…」误切为玩家「极孙尚香弃置」（真实日志已复现该缺陷）。
_RULES: List[Tuple[str, re.Pattern]] = [
    ("MATCH_START", re.compile(r"^对局开始$")),
    ("TURN_START", re.compile(r"^第(\d+)轮\s*(.+?)的回合$")),
    ("GAIN_FROM_DISCARD", re.compile(r"^(.+?)从弃牌堆获得(.+)$")),
    ("DRAW", re.compile(r"^(.+?)从摸牌堆获得【(" + CARD_INNER + r")】$")),
    ("DRAW", re.compile(r"^(.+?)从摸牌堆获得(\d+)张$")),
    ("REVEAL_HAND", re.compile(r"^(.+?)展示手牌(.+)$")),
    ("DISCARD_HAND", re.compile(r"^(.+?)弃置手牌(.+)$")),
    ("DISCARD_EQUIP", re.compile(r"^(.+?)弃置装备(.+)$")),
    ("EQUIP", re.compile(r"^(.+?)装备【(" + CARD_INNER + r")】$")),
    ("USE_CARD", re.compile(r"^(.+?)对(.+?)使用【(" + CARD_INNER + r")】$")),
    ("USE_CARD", re.compile(r"^(.+?)使用【(" + CARD_INNER + r")】$")),
    ("SKILL_ACTIVATE", re.compile(r"^(.+?)对(.+?)发动\u201c(.+?)\u201d$")),
    ("SKILL_ACTIVATE", re.compile(r"^(.+?)发动\u201c(.+?)\u201d$")),
    ("DAMAGE", re.compile(r"^(.+?)受到(\d+)点伤害，体力值为(-?\d+)$")),
    ("DYING", re.compile(r"^(.+?)进入濒死状态$")),
    ("ASK_PEACH", re.compile(r"^(.+?)向全场求(\d+)个桃$")),
    ("DEATH", re.compile(r"^(.+?)阵亡$")),
]


def parse_card(token: str) -> dict:
    """解析卡牌文本（不含【】）。无法识别花色点数时保留 name 并标 unknown。"""
    token = token.strip()
    if token.endswith("-虚拟"):
        return {"name": token[: -len("-虚拟")], "suit": None, "rank": None, "virtual": True}
    m = _SUIT_RANK.match(token)
    if m:
        return {"name": m.group(1), "suit": m.group(2), "rank": m.group(3), "virtual": False}
    return {"name": token, "suit": None, "rank": None, "virtual": False, "unknown_card_token": True}


def _parse_cards(text: str) -> List[dict]:
    return [parse_card(t) for t in _CARD_TOKEN.findall(text)]


@dataclass
class Event:
    event_id: str
    type: str
    line_no: int
    source_line: str
    payload: dict = field(default_factory=dict)
    parse_confidence: float = 1.0

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "type": self.type,
            "line_no": self.line_no,
            "source_line": self.source_line,
            "parse_confidence": self.parse_confidence,
            "payload": self.payload,
        }


@dataclass
class ParsedLog:
    match_id: str
    events: List[Event] = field(default_factory=list)
    unparsed: List[Event] = field(default_factory=list)
    log_format: str = ""
    parser_version: str = PARSER_VERSION

    @property
    def all_events(self) -> List[Event]:
        ev = self.events + self.unparsed
        ev.sort(key=lambda e: e.line_no)
        return ev

    def to_dict(self) -> dict:
        return {
            "match_id": self.match_id,
            "events": len(self.events),
            "unparsed": len(self.unparsed),
            "log_format": self.log_format,
            "parser_version": self.parser_version,
        }


def _build_event(line_no: int, raw: str) -> Optional[Event]:
    eid = f"e{line_no:04d}"
    for etype, pattern in _RULES:
        m = pattern.match(raw)
        if not m:
            continue
        g = m.groups()
        if etype == "MATCH_START":
            return Event(eid, "MATCH_START", line_no, raw, {})
        if etype == "TURN_START":
            return Event(eid, "TURN_START", line_no, raw, {"round": int(g[0]), "player": g[1]})
        if etype == "DRAW":
            if len(g) == 2 and g[1].isdigit():
                return Event(eid, "DRAW", line_no, raw,
                             {"player": g[0], "pile": "摸牌堆", "count": int(g[1]), "revealed": False})
            return Event(eid, "DRAW", line_no, raw,
                         {"player": g[0], "pile": "摸牌堆", "count": 1, "revealed": True,
                          "card": parse_card(g[1])})
        if etype == "EQUIP":
            return Event(eid, "EQUIP", line_no, raw, {"player": g[0], "card": parse_card(g[1])})
        if etype == "GAIN_FROM_DISCARD":
            return Event(eid, "GAIN_FROM_DISCARD", line_no, raw,
                         {"player": g[0], "pile": "弃牌堆", "cards": _parse_cards(g[1])})
        if etype == "REVEAL_HAND":
            return Event(eid, "REVEAL_HAND", line_no, raw,
                         {"player": g[0], "cards": _parse_cards(g[1])})
        if etype == "DISCARD_HAND":
            return Event(eid, "DISCARD_HAND", line_no, raw,
                         {"player": g[0], "cards": _parse_cards(g[1])})
        if etype == "DISCARD_EQUIP":
            return Event(eid, "DISCARD_EQUIP", line_no, raw,
                         {"player": g[0], "cards": _parse_cards(g[1])})
        if etype == "USE_CARD":
            if len(g) == 3:
                return Event(eid, "USE_CARD", line_no, raw,
                             {"player": g[0], "target": g[1], "card": parse_card(g[2]),
                              "target_is_self": g[0] == g[1]})
            return Event(eid, "USE_CARD", line_no, raw,
                         {"player": g[0], "target": None, "card": parse_card(g[1]),
                          "target_is_self": False})
        if etype == "SKILL_ACTIVATE":
            if len(g) == 3:
                return Event(eid, "SKILL_ACTIVATE", line_no, raw,
                             {"player": g[0], "target": g[1], "skill": g[2],
                              "target_is_self": g[0] == g[1]})
            return Event(eid, "SKILL_ACTIVATE", line_no, raw,
                         {"player": g[0], "target": None, "skill": g[1], "target_is_self": False})
        if etype == "DAMAGE":
            return Event(eid, "DAMAGE", line_no, raw,
                         {"victim": g[0], "amount": int(g[1]), "hp_after": int(g[2])})
        if etype == "DYING":
            return Event(eid, "DYING", line_no, raw, {"player": g[0]})
        if etype == "ASK_PEACH":
            return Event(eid, "ASK_PEACH", line_no, raw, {"player": g[0], "count": int(g[1])})
        if etype == "DEATH":
            return Event(eid, "DEATH", line_no, raw, {"player": g[0]})
    return None


def parse_log(normalized: NormalizedLog) -> ParsedLog:
    """逐行解析；未命中句式 → UNPARSED（保留原文，parse_confidence=0）。

    两种日志格式：
        - sgs-native-text/0.1：逐句原子句，走 _build_event 的 17 类句式表。
        - sgs-tag-events/0.1 ：[MATCH NN][轮次][EVENT NNN] 散文摘要，走 _parse_tag_log。
    """
    from .tag_adapter import TAG_LOG_FORMAT  # 延迟导入，避免模块级循环依赖
    if normalized.log_format == TAG_LOG_FORMAT:
        return _parse_tag_log(normalized)

    parsed = ParsedLog(match_id=normalized.match_id, log_format=normalized.log_format)
    for ln in normalized.content_lines:
        ev = _build_event(ln.line_no, ln.raw)
        if ev is None:
            parsed.unparsed.append(
                Event(f"e{ln.line_no:04d}", "UNPARSED", ln.line_no, ln.raw,
                      {"reason": "未命中任何已注册句式（共 17 类）", "raw": ln.raw},
                      parse_confidence=0.0)
            )
        else:
            parsed.events.append(ev)
    return parsed


# ======================================================================================
# tag 格式分支（sgs-tag-events/0.1）
#
# 背景（§4 / §33）：该格式一条 EVENT 正文常是「一段摘要」（含多个动作 + 多处体力跃迁），
# 而非一条原子句。本分支只抽取日志**显式记录**的事实，并按文本顺序拆为多个原子事件：
#     - 动作主体/受伤者归属采用「就近原则」（就近出现的武将名），payload 打 tag_derived=True；
#     - 绝不新增日志未记录的动作、目标、手牌或阶段；
#     - 轮次来自 [第N轮]/[第X至Y轮]/[开局] 标签，回合角色由动作主体推断（inferred=True 标注）。
# ======================================================================================

# 去掉行首的 [MATCH NN] 前缀后，控制行（非事件）形如 [START]/[SETUP]/[END]。
_TAG_MATCH_PREFIX = re.compile(r"^\[MATCH\s*\d+\]\s*")
_TAG_CTRL = re.compile(r"^\[(START|SETUP|END|LOG_TYPE|FORMAT)\]\s*")
_TAG_EVENT_RE = re.compile(r"^\[([^\]]+)\]\[EVENT\s*(\d+)\]\s*(.*)$")

_HP_ARROW = re.compile(r"(\d+)\s*→\s*(\d+)")
# 「死亡/阵亡/濒死」必须处在**分句末尾**（后接句读或行尾）才算「某角色死亡/濒死」这一谓词。
# 动机（真实样例已复现）：散文里存在把该词当**定语/规则名**的写法——
#   「张飞按本样例死亡队友规则摸三张」的「死亡队友」、「不能回复已死亡曹操」的「已死亡曹操」、
#   「完杀禁止非濒死其他角色用桃」的「非濒死其他角色」。
# 若不加边界约束，会把「死亡」当作谓词、就近归因给前一个武将名 → 造出**虚假的 DEATH/DYING**，
# 进而把仍存活角色标记为阵亡（§4 禁止）。加负向边界后仅保留谓词用法。
_DEATH_RE = re.compile(r"(?:死亡|阵亡)(?=[，。；、！？\s]|$)")
_DYING_RE = re.compile(r"濒死(?=[，。；、！？\s]|$)")
_DRAW_RE = re.compile(r"摸(?P<n>[一二三四五六七八九十\d]+)张")
_EQUIP_RE = re.compile(r"装备(?P<rest>[^，。；]{1,8})")

# 可被「使用/打出」的牌名（按长度降序构造 alternation，保证长名优先匹配）。
_TAG_CARD_WORDS = [
    "过河拆桥", "顺手牵羊", "铁索连环", "南蛮入侵", "万箭齐发", "无懈可击",
    "兵粮寸断", "乐不思蜀", "雷杀", "火杀", "酒杀", "决斗", "火攻",
    "南蛮", "闪电", "杀", "桃", "酒",
]
_TAG_CARD_ALT = "|".join(re.escape(c) for c in sorted(_TAG_CARD_WORDS, key=len, reverse=True))

# 技能白名单：仅用于「发动<技能名>」的显式措辞识别，避免把样例裁定说明误当发动。
_TAG_SKILL_WORDS = [
    "制衡", "仁德", "龙胆", "无双", "铁骑", "奇袭", "国色", "洛神", "流离", "集智",
    "倾国", "苦肉", "青囊", "遗计", "裸衣", "刚烈", "结姻", "枭姬", "耀武", "英姿",
    "反间", "反馈", "连营", "克己", "天香", "同疾", "据守", "武圣", "狂骨", "猛进",
    "天义", "享乐", "节命", "驱虎", "神速", "好施", "缔盟", "再起", "八阵", "看破",
    "火计", "乱击", "祸首", "奸雄", "双雄", "涅槃", "完杀", "急救", "狂骨", "遗计",
]
_TAG_SKILL_ALT = "|".join(re.escape(s) for s in sorted(set(_TAG_SKILL_WORDS), key=len, reverse=True))
_SKILL_ACT_RE = re.compile(
    r"发动[“\"]?(?P<skill>" + _TAG_SKILL_ALT + r")[”\"]?"
    r"|发动[“\"](?P<skill2>[^”\"]{1,8})[”\"]"
)


def _canonical_map(names: List[str]) -> Dict[str, str]:
    """武将声明原名 → {匹配变体: 声明原名}。

    日志散文常把 3 字及以上的武将名省略为 2 字简称（如「卧龙诸葛」→「卧龙」）。
    此处只对该简称**唯一可解析**（不与任何其他声明名冲突）时才建立映射，
    映射目标始终是 [SETUP] 显式声明的原名——不新造身份、不跨名猜测（§25）。
    """
    uniq = [n for n in dict.fromkeys(names) if n]
    canon: Dict[str, str] = {n: n for n in uniq}
    for n in uniq:
        if len(n) >= 3:
            short = n[:2]
            if not any(o != n and o.startswith(short) for o in uniq):
                canon.setdefault(short, n)
    return canon


def _name_variants(names: List[str]) -> List[str]:
    """武将名 → 匹配变体（含省略简称）：3 字及以上的名字允许 2 字简称，且该简称不与其他名字冲突。"""
    return sorted(_canonical_map(names).keys(), key=len, reverse=True)


def _name_spans(text: str, name_re: "re.Pattern") -> List[Tuple[int, int, str]]:
    if name_re is None:
        return []
    return [(m.start(), m.end(), m.group(0)) for m in name_re.finditer(text)]


def _last_before(spans: List[Tuple[int, int, str]], pos: int) -> Optional[str]:
    """就近原则：pos 之前、起始位置最靠后的武将名。"""
    best = None
    for s, e, n in spans:
        if e <= pos and (best is None or s > best[0]):
            best = (s, e, n)
    return best[2] if best else None


def _last_before_excluding(spans: List[Tuple[int, int, str]], pos: int,
                           exclude: Optional[str]) -> Optional[str]:
    """就近原则，但排除 exclude（通常为目标名）。

    动机（真实日志已复现）：`X杀Y` 类散文中，`<牌><目标名>` 命中的起点之前，
    最近的名字常是**前一分句的宾语（甚至就是目标自己）**，而非动作主体。
    例如「甘宁…拆掉大乔一张…，再杀大乔」中，"杀大乔" 前最近的名字是「大乔」；
    取「前一个不等于目标的名字」才能得到真正的主体「甘宁」。
    """
    best = None
    for s, e, n in spans:
        if e <= pos and n != exclude and (best is None or s > best[0]):
            best = (s, e, n)
    return best[2] if best else None


def _first_after_close(text: str, spans: List[Tuple[int, int, str]], pos: int,
                       max_gap: int = 2) -> Optional[str]:
    """pos 之后紧邻（允许极短且无标点的间隔）的武将名；否则返回 None（禁止远距离猜测目标）。"""
    best = None
    for s, e, n in spans:
        if s >= pos and (best is None or s < best[0]):
            best = (s, e, n)
    if best is None:
        return None
    gap = text[pos:best[0]]
    if len(gap) > max_gap or re.search(r"[，。；、：！？\s]", gap):
        return None
    return best[2]


def _tag_roster_names(header: dict) -> List[str]:
    """[SETUP] 显式声明的武将原名列表（优先座位名，回退阵营名）；无声明则空。"""
    seats = (header or {}).get("seats") or {}
    names = [v for v in seats.values() if v]
    if not names:
        teams = (header or {}).get("teams") or {}
        for v in teams.values():
            names.extend([x for x in v if x])
    return [n for n in dict.fromkeys(names) if n]


def _tag_roster_variants(header: dict) -> List[str]:
    return _name_variants(_tag_roster_names(header))


def _canonicalize_payload(payload: dict, canon: Dict[str, str]) -> None:
    """把 payload 中的武将名字段（player/victim/target）由匹配变体归一为声明原名（§25 仅唯一映射）。"""
    for key in ("player", "victim", "target"):
        v = payload.get(key)
        if isinstance(v, str) and v in canon:
            payload[key] = canon[v]


def _extract_tag_events(body: str, name_alt: str, spans: List[Tuple[int, int, str]]) -> List[Tuple[str, dict]]:
    """一段 EVENT 摘要 → 按文本顺序排列的 (事件类型, payload) 列表（不猜测、不补全）。"""
    from .tag_adapter import cn_to_int  # 延迟导入，避免模块级循环依赖

    marks: List[Tuple[int, int, str, dict]] = []  # (起始位置, 次序权重, 类型, payload)

    # 1) 体力跃迁 X→Y：显式记录的两点体力，降→DAMAGE，升→RECOVER。
    for m in _HP_ARROW.finditer(body):
        a, b = int(m.group(1)), int(m.group(2))
        if a == b:
            continue
        victim = _last_before(spans, m.start())
        if victim is None:
            continue
        if b < a:
            marks.append((m.start(), 0, "DAMAGE",
                          {"victim": victim, "amount": a - b, "hp_after": b,
                           "hp_from": a, "tag_derived": True}))
        else:
            marks.append((m.start(), 0, "RECOVER",
                          {"player": victim, "amount": b - a, "hp_after": b,
                           "hp_from": a, "tag_derived": True}))

    # 2) 死亡 / 濒死
    for m in _DEATH_RE.finditer(body):
        p = _last_before(spans, m.start())
        if p:
            marks.append((m.start(), 0, "DEATH",
                          {"player": p, "tag_derived": True, "keyword": m.group(0)}))
    for m in _DYING_RE.finditer(body):
        p = _last_before(spans, m.start())
        if p:
            marks.append((m.start(), 0, "DYING", {"player": p, "tag_derived": True}))

    # 3) 使用牌（三类句式，按起始位置去重，保留信息最全的一条）
    usage_targeted = re.compile(r"对(?P<tgt>" + name_alt + r")[^，。；]{0,4}(?P<card>" + _TAG_CARD_ALT + r")")
    usage_verb = re.compile(r"(?:使用|打出)(?P<card>" + _TAG_CARD_ALT + r")")
    card_target = re.compile(r"(?P<card>" + _TAG_CARD_ALT + r")(?P<tgt>" + name_alt + r")")
    usages: dict = {}
    for pat in (usage_targeted, usage_verb, card_target):
        for m in pat.finditer(body):
            gd = m.groupdict()
            card = gd.get("card")
            if not card:
                continue
            usages.setdefault(m.start(), {"card": card, "tgt": gd.get("tgt"), "end": m.end()})
    for start, info in usages.items():
        tgt = info["tgt"] or _first_after_close(body, spans, info["end"], max_gap=2)
        actor = _last_before(spans, start)
        # 目标已给出时，动作主体取「前一个不等于目标的名字」，避免把前一分句的宾语
        # （或目标本人）误判为出牌者（见 _last_before_excluding 的说明）。
        if tgt is not None and actor == tgt:
            actor = _last_before_excluding(spans, start, tgt)
        if actor is None:
            continue
        marks.append((start, 1, "USE_CARD",
                      {"player": actor, "target": tgt, "card": parse_card(info["card"]),
                       "target_is_self": (tgt == actor), "tag_derived": True}))

    # 4) 技能发动（仅显式「发动X」措辞）
    for m in _SKILL_ACT_RE.finditer(body):
        skill = m.group("skill") or m.group("skill2")
        actor = _last_before(spans, m.start())
        if actor is None or not skill:
            continue
        marks.append((m.start(), 0, "SKILL_ACTIVATE",
                      {"player": actor, "skill": skill, "target": None,
                       "target_is_self": False, "tag_derived": True}))

    # 5) 摸牌
    for m in _DRAW_RE.finditer(body):
        actor = _last_before(spans, m.start())
        if actor is None:
            continue
        cnt = cn_to_int(m.group("n"))
        if cnt is None:
            continue
        marks.append((m.start(), 0, "DRAW",
                      {"player": actor, "pile": "摸牌堆", "count": cnt,
                       "revealed": False, "tag_derived": True}))

    # 6) 装备
    for m in _EQUIP_RE.finditer(body):
        actor = _last_before(spans, m.start())
        if actor is None:
            continue
        marks.append((m.start(), 0, "EQUIP",
                      {"player": actor, "card": parse_card(m.group("rest").strip()),
                       "tag_derived": True}))

    marks.sort(key=lambda x: (x[0], x[1]))
    return [(t, p) for _, _, t, p in marks]


def _parse_tag_log(normalized: NormalizedLog) -> ParsedLog:
    """tag 格式：逐行抽取原子事件；[START]/[SETUP]/[END] 由 header 承载，此处跳过。"""
    from .tag_adapter import decode_round_label, cn_to_int as _cn  # noqa: F401

    parsed = ParsedLog(match_id=normalized.match_id, log_format=normalized.log_format)
    declared_names = _tag_roster_names(normalized.header)
    canon = _canonical_map(declared_names)
    variants = sorted(canon.keys(), key=len, reverse=True)
    name_re = re.compile("|".join(re.escape(v) for v in variants)) if variants else None
    name_alt = name_re.pattern if name_re else r"(?!)"  # 无阵容声明时永不匹配（不猜测）
    if not variants:
        parsed.unparsed.append(
            Event("e0000", "UNPARSED", 0, "",
                  {"reason": "[SETUP] 未声明座位/阵容 → 无法归属动作主体（不猜测）", "raw": ""},
                  parse_confidence=0.0)
        )

    last_actor: Optional[str] = None
    last_round: Optional[int] = None
    for ln in normalized.content_lines:
        raw = ln.raw
        body0 = _TAG_MATCH_PREFIX.sub("", raw).strip()
        if not body0 or _TAG_CTRL.match(body0):
            continue
        m = _TAG_EVENT_RE.match(body0)
        if not m:
            parsed.unparsed.append(
                Event(f"e{ln.line_no:04d}", "UNPARSED", ln.line_no, raw,
                      {"reason": "tag 格式未识别行", "raw": raw}, parse_confidence=0.0)
            )
            continue
        label, evno, body = m.group(1), m.group(2), m.group(3)
        r = decode_round_label(label)[0]
        if r is not None:
            last_round = r
        spans = _name_spans(body, name_re)
        k = 0
        for etype, payload in _extract_tag_events(body, name_alt, spans):
            # 变体名（如「卧龙」）→ 声明原名（如「卧龙诸葛」），保证 roster/状态同一身份（§25）。
            _canonicalize_payload(payload, canon)
            actor = payload.get("player") if etype in ("USE_CARD", "SKILL_ACTIVATE") else None
            # 回合角色变化、或轮次推进时，补一个（推断的）TURN_START，
            # 使窗口检测能区分出牌阶段动作与响应窗口（见 decision_detector）。
            if actor is not None and last_round is not None and (
                last_actor is None or actor != last_actor
                or _need_turn_start(parsed, last_round, r)
            ):
                parsed.events.append(
                    Event(f"e{ln.line_no:04d}.{k:02d}", "TURN_START", ln.line_no, raw,
                          {"round": last_round, "player": actor, "inferred": True,
                           "round_label": label}, parse_confidence=0.6))
                k += 1
            if actor:
                last_actor = actor
            payload.setdefault("event_no", int(evno) if evno.isdigit() else None)
            payload.setdefault("round_label", label)
            parsed.events.append(
                Event(f"e{ln.line_no:04d}.{k:02d}", etype, ln.line_no, raw, payload,
                      parse_confidence=0.7))
            k += 1
    return parsed


def _need_turn_start(parsed: ParsedLog, cur_round: Optional[int], r: Optional[int]) -> bool:
    """轮次较上一条 TURN_START 前进时，也需要补发 TURN_START（保证 state.round 更新）。"""
    if not parsed.events:
        return True
    for ev in reversed(parsed.events):
        if ev.type == "TURN_START":
            return ev.payload.get("round") != cur_round
    return True
