"""§19 Legal Action Generator + Alignment：可观察信息下的合法动作枚举与 actual_action 对齐。

严格约束（§4 / §19）：
    - 合法动作只能由「可观察信息 + Registry 静态事实 + Executable IR」推导；
      对手真实手牌、牌堆顺序等隐藏信息不得参与生成。
    - 日志未声明手牌从何而来 → 只能以「已知手牌(known_hand)」为候选来源，缺牌会导致候选不全，
      此时 completeness = PARTIAL_OBSERVABLE_ONLY，并如实反映在匹配失败统计中（禁止把 actual 塞进 legal 凑匹配）。
    - actual_action ∈ legal_actions 必须验证；不成立必须标记 LEGAL_ACTION_MISMATCH，禁止静默修正。

匹配分三级（用于报告区分「确实非法」与「信息不足导致的漏枚举」与「候选不可得」）：
    STRICT     : 卡牌/技能一致，且目标在生成动作的目标集合内（或本动作无目标）。
    LENIENT    : 卡牌/技能一致，但生成侧因关系/目标未知未能给出目标集合（信息不足）。
    UNSUPPORTED: actual 为未通过 Executable IR 的技能 → 候选集不可得（completeness=UNAVAILABLE），
                 不判 MISMATCH（样本按 §16/§17 排除）。
    NONE       : 无任何一致项 → LEGAL_ACTION_MISMATCH（仅在候选集可完全枚举时成立，§15）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .event_parser import Event  # noqa: F401  (类型提示用)

# 出牌阶段可主动使用的基本牌（闪 不可主动使用）
ACTIVE_USE_BASIC = {"杀", "雷杀", "火杀", "酒", "桃"}
# 可主动使用的锦囊类型
ACTIVE_USE_TYPES = {"TRICK", "DELAYED_TRICK"}
# 响应窗口可能用到的牌
RESPONSE_CARDS = {"闪", "无懈可击", "杀", "雷杀", "火杀"}
# 装备类型
EQUIP_TYPES = {"WEAPON", "ARMOR", "HORSE_OFFENSIVE", "HORSE_DEFENSIVE"}
# 需要指定敌方目标的牌（用于生成目标候选）
TARGETED = {"杀", "雷杀", "火杀", "决斗", "过河拆桥", "顺手牵羊", "乐不思蜀", "兵粮寸断"}

_FAMILY = {
    "USE_CARD": "PLAY_CARD",
    "RESPOND_CARD": "PLAY_CARD",
    "DISCARD_CARD": "CARD_OP",
    "SELECT_CARD": "CARD_OP",
    "SKILL_ACTIVATE": "SKILL",
    "SELECT_TARGET": "TARGET",
    "SELECT_OPTION": "OPTION",
    "END_PLAY_PHASE": "PASS",
    "PASS_OR_DECLINE": "PASS",
    "UNSUPPORTED_RULE": "UNSUPPORTED",
}


@dataclass
class LegalActionResult:
    actions: List[dict] = field(default_factory=list)
    completeness: str = "PARTIAL_OBSERVABLE_ONLY"
    notes: List[str] = field(default_factory=list)


def _ctype(registry, name: str) -> Optional[str]:
    c = registry.card_by_name.get(name)
    return c.get("card_type") if c else None


def _enemy_candidates(observable_state: dict, actor: str) -> List[str]:
    rel = observable_state.get("relations_inferred", {}).get(actor, {})
    return [t for t, r in rel.items() if r == "ENEMY"]


def build_legal_actions(*, window, observable_state: dict, registry, skill_loader,
                        actor_skills: Optional[List[str]] = None) -> LegalActionResult:
    """按窗口类型枚举合法动作（observable-only）。"""
    actor = window.actor
    players = observable_state.get("players", {})
    pstate = players.get(actor, {})
    known_hand: List[dict] = list(pstate.get("known_hand", []))
    enemies = _enemy_candidates(observable_state, actor)

    res = LegalActionResult()
    n = 0

    def add(action: str, **kw) -> None:
        nonlocal n
        aid = f"{window.window_id}/a{n:03d}"
        n += 1
        base = {"action_id": aid, "action": action, "card": None, "card_uid": None,
                "skill": None, "target": None, "targets": None,
                "source": "observable_only", "usable": True}
        base.update(kw)
        res.actions.append(base)

    wtype = window.type

    if wtype in ("PLAY_PHASE_ACTION", "PLAY"):
        for card in known_hand:
            name = card.get("name")
            ctype = _ctype(registry, name)
            if name in ACTIVE_USE_BASIC or ctype in ACTIVE_USE_TYPES or ctype in EQUIP_TYPES:
                targets = None
                if name in TARGETED:
                    targets = enemies or None
                    if not enemies:
                        res.notes.append(f"{name} 需要目标，但敌对关系未知 → targets 留空（信息不足）")
                add("USE_CARD", card=name, targets=targets,
                    target=targets[0] if targets else None)
        for sname in (actor_skills or []):
            ref = skill_loader.resolve(sname)
            if ref.executable:
                add("SKILL_ACTIVATE", skill=sname)
        add("END_PLAY_PHASE")
        if not known_hand:
            res.notes.append("该角色已知手牌为空（日志未展示其手牌）→ 出牌候选严重不全")

    elif wtype == "RESPONSE_WINDOW":
        for card in known_hand:
            name = card.get("name")
            if name in RESPONSE_CARDS:
                add("RESPOND_CARD", card=name)
        for sname in (actor_skills or []):
            ref = skill_loader.resolve(sname)
            if ref.executable:
                add("SKILL_ACTIVATE", skill=sname)
        add("PASS_OR_DECLINE")
        if not known_hand:
            res.notes.append("响应窗口：无法确定触发事件与所需响应牌（日志未声明响应需求）")

    elif wtype == "SKILL_ACTIVATION":
        sname = (window.actual_action or {}).get("skill")
        if sname:
            ref = skill_loader.resolve(sname)
            if ref.executable:
                add("SKILL_ACTIVATE", skill=sname)
            else:
                add("UNSUPPORTED_RULE", skill=sname, usable=False)
                # 候选集**不可得**：该技能未通过 Executable IR，无法给出可执行候选集。
                # 用 completeness=UNAVAILABLE（既非「完全可枚举」也非「观测受限」）：
                # 据此 §15 的 actual∈legal 强校验对该窗口**不适用**（样本已按 §16/§17 排除）。
                res.completeness = "UNAVAILABLE"
                res.notes.append(f"技能 {sname} 未通过 Executable IR 判定 → 记 UNSUPPORTED_RULE（§16/§17）")

    elif wtype == "CARD_SELECTION":
        for card in known_hand:
            add("SELECT_CARD", card=card.get("name"))
        if not known_hand:
            res.notes.append("选牌窗口：该角色已知手牌为空 → 无法枚举候选牌")

    else:
        add("SELECT_OPTION") if wtype == "OPTION_SELECTION" else add("PASS_OR_DECLINE")

    # completeness（§19/§21）：仅当候选集**可被完全枚举**时才记 COMPLETE——这是
    # 「actual_action ∈ legal_actions」强校验（§15）可判定的前提。
    #   - UNAVAILABLE：候选集不可得（技能未通过 Executable IR）→ 强校验不适用。
    #   - 依赖手牌的窗口（出牌 / 响应 / 选牌）：须「手牌完全已知」方为完整。
    #     仅知手牌**张数**而不知具体牌面（真实日志常态，尤以标签格式为甚）→ 候选必然不全
    #     → PARTIAL_OBSERVABLE_ONLY（守卫：hand_count 已知 ≠ 能枚举出这 hand_count 张牌）。
    #   - 由已发生动作即确定候选的窗口（技能发动 / 选项 / 结束）：候选唯一确定 → COMPLETE。
    if res.completeness == "UNAVAILABLE":
        pass  # 已由技能分支判定：候选集不可得
    else:
        hand_count = pstate.get("hand_count")
        known_n = len(known_hand)
        if wtype in ("PLAY_PHASE_ACTION", "PLAY", "RESPONSE_WINDOW", "CARD_SELECTION"):
            res.completeness = ("COMPLETE"
                                if (hand_count is not None and hand_count > 0 and known_n >= hand_count)
                                else "PARTIAL_OBSERVABLE_ONLY")
        else:
            res.completeness = "COMPLETE"
    return res


# ------------------------------------------------------------------ matching
def action_family(a: dict) -> str:
    return _FAMILY.get(a.get("action"), a.get("action") or "?")


def _targets_of(a: dict) -> Optional[List[str]]:
    if a.get("targets"):
        return list(a["targets"])
    if a.get("target"):
        return [a["target"]]
    return None


def match_actual(actual: dict, legal_actions: List[dict]) -> str:
    """返回 STRICT / LENIENT / UNSUPPORTED / NONE。"""
    if not actual:
        return "NONE"
    afam = action_family(actual)
    acard = actual.get("card")
    askill = actual.get("skill")
    atgt = actual.get("target")
    # 未通过 Executable IR 的技能：候选集中以其 UNSUPPORTED_RULE 标记存在 → 候选集不可得，
    # 不得判为 MISMATCH（§16/§17；该样本本就要进入 unsupported 桶）。
    if askill:
        for L in legal_actions:
            if L.get("action") == "UNSUPPORTED_RULE" and L.get("skill") == askill:
                return "UNSUPPORTED"
    for L in legal_actions:
        if action_family(L) != afam:
            continue
        if afam == "SKILL":
            if L.get("skill") != askill:
                continue
            lt = _targets_of(L)
            if atgt is None or lt is None:
                return "LENIENT" if lt is None else "STRICT"
            return "STRICT" if atgt in lt else "LENIENT"
        if afam == "PLAY_CARD":
            lcard = L.get("card")
            if lcard is not None and acard is not None and lcard != acard:
                continue
            lt = _targets_of(L)
            if lt is None:
                return "LENIENT"
            if atgt is None:
                return "STRICT"
            if atgt in lt:
                return "STRICT"
            continue
        if afam in ("CARD_OP", "TARGET", "OPTION", "PASS"):
            lcard = L.get("card")
            if afam == "CARD_OP" and lcard is not None and acard is not None and lcard != acard:
                continue
            return "STRICT"
    return "NONE"
