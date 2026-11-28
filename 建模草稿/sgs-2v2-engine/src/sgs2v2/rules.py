# -*- coding: utf-8 -*-
"""§14 合法动作生成与校验（规则层，不进入模型）。

设计原则（§2 / §14 / §24 / §30）：
    最基础的合法性由外部规则引擎负责；策略模型只负责在合法动作里选择。
    本模块的依据全部来自 data/卡牌数据/cards.json 的 official_text 原文：
        - 每条牌面规则都在 CURATED_SPECS 里附带 evidence 原文片段；
        - 加载时逐条断言 evidence 确实是 official_text 的子串（§24 一致性检查）；
        - 未被 CURATED_SPECS 覆盖的牌一律判为 UNSUPPORTED 并报错，禁止静默猜测。
    §14.1：Pass / Decline 必须是一等合法动作，任何"可选"窗口都必须同时给出拒绝项。

牌面事实来源：《三国杀2v2黄金牌库.xlsx》official_text（逐字保留）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .coords import CoordinateError, Topology, attack_range_of, can_reach, effective_distance

# 动作类型（与 Schema $defs/LegalAction.type 一致）
ACTION_TYPES: tuple[str, ...] = (
    "USE_CARD", "PLAY_CARD", "RESPOND_CARD", "EQUIP", "DISCARD", "DISCARD_PHASE_SELECT",
    "ACTIVATE_SKILL", "DECLINE_SKILL", "PASS", "END_PHASE", "CHOOSE_TARGET",
    "CHOOSE_OPTION", "CHOOSE_CARD", "ADD_TARGET", "DECLINE_ADDITIONAL_TARGET",
    "RESPOND_NO_CARD", "DECLINE_RESCUE", "CONFIRM_JUDGE_OVERRIDE", "DECLINE_JUDGE_OVERRIDE",
    "RECAST_CARD", "ULTIMATE_SKILL",
)

# §14.1 强制拒绝项：这些窗口必须存在对应的"不做"动作
REQUIRED_DECLINE_BY_WINDOW: Mapping[str, tuple[str, ...]] = {
    "PLAY_PHASE_ACTION": ("END_PHASE",),
    "RESPONSE_DODGE": ("RESPOND_NO_CARD",),
    "RESPONSE_SLASH": ("RESPOND_NO_CARD",),
    "RESPONSE_PEACH_DYING": ("DECLINE_RESCUE",),
    "RESPONSE_NULLIFY": ("PASS",),
    "RESPONSE_NULLIFY_CHAIN": ("PASS",),
    "OPTIONAL_SKILL_TRIGGER": ("DECLINE_SKILL",),
    "ADDITIONAL_TARGET": ("DECLINE_ADDITIONAL_TARGET",),
    "JUDGE_OVERRIDE": ("DECLINE_JUDGE_OVERRIDE",),
}
DECLINE_ACTIONS: frozenset[str] = frozenset(
    {"PASS", "END_PHASE", "DECLINE_SKILL", "RESPOND_NO_CARD", "DECLINE_RESCUE",
     "DECLINE_ADDITIONAL_TARGET", "DECLINE_JUDGE_OVERRIDE"}
)

# 规则层已识别但尚未由官方文本一锤定音的开放问题（§25：显式记录，禁止静默填默认值）。
KNOWN_OPEN_QUESTIONS: tuple[str, ...] = (
    "铁索连环原文『对一至两名角色使用』未写『其他』，是否允许指定自己待核；当前按仅其他角色处理。",
    "2v2 队友之间是否豁免距离待核；当前 coords.DISTANCE_NOTE 记录为未做队友豁免。",
    "借刀杀人的 B 是否可为使用者自己，原文只限定 B 在 A 的攻击范围内；当前未排除使用者。",
)

# 距离判定模式
DIST_ATTACK_RANGE = "ATTACK_RANGE"   # 原文『攻击范围内』
DIST_LE_1 = "LE_1"                   # 原文『距离 1 以内』
DIST_UNLIMITED = "UNLIMITED"         # 原文『无距离限制』或单体牌未作距离限定

# 目标模板
T_SELF = "SELF"
T_SINGLE_OTHER = "SINGLE_OTHER"
T_SINGLE_OTHER_WITH_CARDS = "SINGLE_OTHER_WITH_CARDS"
T_SINGLE_OTHER_WOUNDED = "SINGLE_OTHER_WOUNDED"
T_WOUNDED_ANY = "WOUNDED_ANY"          # 含自己
T_HAS_HAND_ANY = "HAS_HAND_ANY"        # 含自己
T_ALL_OTHERS = "ALL_OTHERS"
T_ALL = "ALL"
T_ONE_TO_TWO_OTHER = "ONE_TO_TWO_OTHER"
T_BORROW_SWORD = "BORROW_SWORD"        # 借刀杀人：有武器的他人 A + A 攻击范围内的 B
T_RESPONSE_ONLY = "RESPONSE_ONLY"
T_EQUIP = "EQUIP"


class RuleError(RuntimeError):
    """规则层致命错误。对应 §25『必须停止』。"""


@dataclass(frozen=True)
class CardRuleSpec:
    card_def_id: str
    name: str
    card_type: str
    template: str
    distance: str = DIST_UNLIMITED
    play_per_turn: int | None = None   # None = 出牌阶段不限次数
    response_only: bool = False
    group: bool = False
    delayed: bool = False
    recast: bool = False
    evidence: tuple[str, ...] = ()


# 逐条牌面规则。evidence 必须能在 official_text 中找到（加载时自动断言）。
CURATED_SPECS: Mapping[str, dict[str, Any]] = {
    "slash": dict(template=T_SINGLE_OTHER, distance=DIST_ATTACK_RANGE, play_per_turn=1,
                  evidence=("对你攻击范围内的一名其他角色", "每回合默认只能用一张")),
    "slash_fire": dict(template=T_SINGLE_OTHER, distance=DIST_ATTACK_RANGE,
                       evidence=("对你攻击范围内一名其他角色",)),
    "slash_thunder": dict(template=T_SINGLE_OTHER, distance=DIST_ATTACK_RANGE,
                          evidence=("对你攻击范围内一名其他角色",)),
    "dodge": dict(template=T_RESPONSE_ONLY, response_only=True,
                  evidence=("通常只能在回合外（被指定为目标时）打出",)),
    "peach": dict(template=T_WOUNDED_ANY,
                  evidence=("对一名已受伤角色（含自己）使用",)),
    "wine": dict(template=T_SELF, play_per_turn=1,
                 evidence=("出牌阶段限一次对自己使用",)),
    "trick_tiesuo": dict(template=T_ONE_TO_TWO_OTHER, recast=True,
                         evidence=("对一至两名角色使用", "重铸：出牌阶段可弃此牌摸一张牌")),
    "trick_bingliang": dict(template=T_SINGLE_OTHER, distance=DIST_LE_1, delayed=True,
                            evidence=("对距离 1 以内的一名其他角色使用并置于其判定区",)),
    "trick_huogong": dict(template=T_HAS_HAND_ANY,
                          evidence=("对一名有手牌的角色使用（可以是自己）",)),
    "trick_lebu": dict(template=T_SINGLE_OTHER, delayed=True,
                       evidence=("对一名其他角色使用并置于其判定区",)),
    "trick_jiedao": dict(template=T_BORROW_SWORD,
                         evidence=("对装备区有武器的一名其他角色 A 使用",)),
    "trick_wuxie": dict(template=T_RESPONSE_ONLY, response_only=True,
                        evidence=("抵消该锦囊对其产生的效果",)),
    "trick_taoyuan": dict(template=T_ALL, group=True,
                          evidence=("对所有角色使用",)),
    "trick_shandian": dict(template=T_SELF, delayed=True,
                           evidence=("出牌阶段对自己使用并置于你的判定区",)),
    "trick_wanjian": dict(template=T_ALL_OTHERS, group=True,
                          evidence=("对除你外所有角色使用",)),
    "trick_nanman": dict(template=T_ALL_OTHERS, group=True,
                         evidence=("对除你外所有角色使用",)),
    "trick_juedou": dict(template=T_SINGLE_OTHER,
                         evidence=("对一名其他角色使用：由目标开始",)),
    "trick_wuzhongshengyou": dict(template=T_SELF,
                                  evidence=("出牌阶段对自己使用，摸两张牌",)),
    "trick_wugu": dict(template=T_ALL, group=True,
                       evidence=("对所有角色使用，亮出等于存活角色数的牌",)),
    "trick_guohe": dict(template=T_SINGLE_OTHER_WITH_CARDS, distance=DIST_UNLIMITED,
                        evidence=("对任意一名区域内有牌的其他角色使用（无距离限制）",)),
    "trick_shunshou": dict(template=T_SINGLE_OTHER_WITH_CARDS, distance=DIST_LE_1,
                           evidence=("对与你距离 1 以内、且区域内有牌的一名其他角色使用",)),
}

EQUIP_TYPES: tuple[str, ...] = ("WEAPON", "ARMOR", "HORSE_DEFENSIVE", "HORSE_OFFENSIVE")


# ---------------------------------------------------------------- 规则表加载
def build_rule_specs(registry: Any) -> dict[str, CardRuleSpec]:
    """从注册表牌库构建逐牌规则表；任何一张无法归类即报错（§24 / §25）。"""
    specs: dict[str, CardRuleSpec] = {}
    unsupported: list[str] = []
    for card in registry.cards:
        cid, ctype, text = card["card_def_id"], card["card_type"], card["official_text"]
        if ctype in EQUIP_TYPES:
            specs[cid] = CardRuleSpec(
                card_def_id=cid, name=card["name"], card_type=ctype, template=T_EQUIP,
                evidence=(card["name"],),
            )
            continue
        entry = CURATED_SPECS.get(cid)
        if entry is None:
            unsupported.append(cid)
            continue
        ev = tuple(entry.get("evidence", ()))
        missing = [e for e in ev if e not in text]
        if missing:
            unsupported.append(f"{cid}（原文缺少佐证片段 {missing}）")
            continue
        specs[cid] = CardRuleSpec(
            card_def_id=cid, name=card["name"], card_type=ctype,
            template=entry["template"],
            distance=entry.get("distance", DIST_UNLIMITED),
            play_per_turn=entry.get("play_per_turn"),
            response_only=entry.get("response_only", False),
            group=entry.get("group", False),
            delayed=entry.get("delayed", False),
            recast=entry.get("recast", False),
            evidence=ev,
        )
    if unsupported:
        raise RuleError(
            "以下牌面规则无法从 official_text 得到佐证，必须补规则或补原文，禁止猜测（§24/§25）："
            + "; ".join(unsupported)
        )
    if len(specs) != len(registry.cards):
        raise RuleError(f"规则表覆盖 {len(specs)} 张，牌库有 {len(registry.cards)} 张，存在遗漏")
    return specs


# ------------------------------------------------------------------ 修饰符
def modifier_active(modifiers: Sequence[Mapping[str, Any]], rule: str,
                    target: str | None = None) -> bool:
    for m in modifiers or ():
        if m.get("rule") != rule:
            continue
        t = m.get("target")
        if t is None or target is None or t == target:
            return True
    return False


def _bypasses_distance(modifiers: Sequence[Mapping[str, Any]], actor: str) -> bool:
    for m in modifiers or ():
        if m.get("rule") == "SLASH_DISTANCE_CHECK" and m.get("operation") == "BYPASS":
            t = m.get("target")
            if t is None or t == actor:
                return True
    return False


# ------------------------------------------------------------------ 上下文
@dataclass
class PlayContext:
    """出牌阶段动作生成上下文。所有字段显式给出，不设隐式默认（§25）。"""

    actor: str
    players: Mapping[str, Mapping[str, Any]]
    topology: Topology
    registry: Any
    hand: Sequence[Mapping[str, Any]]
    rule_specs: Mapping[str, CardRuleSpec] = field(default_factory=dict)
    slash_used: int = 0
    wine_used: int = 0
    rule_modifiers: Sequence[Mapping[str, Any]] = ()
    optional_skills: Sequence[str] = ()

    def __post_init__(self) -> None:
        if not self.rule_specs:
            self.rule_specs = build_rule_specs(self.registry)
        if self.actor not in self.players:
            raise RuleError(f"actor {self.actor!r} 不在 players 中")

    @property
    def alive(self) -> list[str]:
        return [p for p, s in self.players.items() if s.get("alive")]

    def others_alive(self) -> list[str]:
        return [p for p in self.alive if p != self.actor]

    def _spec(self, card_def_id: str) -> CardRuleSpec:
        s = self.rule_specs.get(card_def_id)
        if s is None:
            raise RuleError(f"牌 {card_def_id!r} 无规则条目，禁止猜测其合法性（§24）")
        return s

    # -------------------------------------------------------- 距离与目标
    def slash_targets(self) -> list[str]:
        """【杀】合法目标：存活的其他角色，排除 CANNOT_BE_SLASH_TARGET 修正，且攻击范围够到。"""
        out: list[str] = []
        for t in self.others_alive():
            if modifier_active(self.rule_modifiers, "CANNOT_BE_SLASH_TARGET", t):
                continue
            if self.slash_reaches(t):
                out.append(t)
        return out

    def slash_reaches(self, target: str) -> bool:
        if _bypasses_distance(self.rule_modifiers, self.actor):
            return True
        return can_reach(self.topology, self.alive, self.actor, target, self.players, self.registry)

    def trick_in_distance(self, target: str, spec: CardRuleSpec) -> bool:
        if spec.distance == DIST_UNLIMITED:
            return True
        d = effective_distance(self.topology, self.alive, self.actor, target,
                               self.players, self.registry)
        if spec.distance == DIST_LE_1:
            return d <= 1
        if spec.distance == DIST_ATTACK_RANGE:
            return d <= attack_range_of(self.players[self.actor], self.registry)
        raise RuleError(f"未知距离模式 {spec.distance!r}")

    def _has_cards_in_zones(self, target: str) -> bool:
        st = self.players[target]
        return bool(st.get("hand_count", 0) or st.get("equipment") or st.get("judgement_zone"))

    def _weapon_of(self, target: str) -> bool:
        for inst in self.players[target].get("equipment", []) or []:
            cid = inst.get("card_def_id")
            if cid and self.registry.require_card(cid)["card_type"] == "WEAPON":
                return True
        return False

    def legal_targets(self, spec: CardRuleSpec) -> list[tuple[str, ...]]:
        """返回目标组合列表；每个组合是一个 targets 元组。"""
        others = self.others_alive()
        t = spec.template
        if t in (T_SELF, T_RESPONSE_ONLY, T_EQUIP):
            return [()] if t != T_RESPONSE_ONLY else []
        if t == T_ALL_OTHERS:
            return [tuple(others)] if others else []
        if t == T_ALL:
            return [tuple(self.alive)]
        if t == T_SINGLE_OTHER:
            return [(p,) for p in others if self.trick_in_distance(p, spec)]
        if t == T_SINGLE_OTHER_WITH_CARDS:
            return [(p,) for p in others
                    if self.trick_in_distance(p, spec) and self._has_cards_in_zones(p)]
        if t == T_WOUNDED_ANY:
            return [(p,) for p in self.alive
                    if self.players[p]["hp"] < self.players[p]["character"]["max_hp"]]
        if t == T_HAS_HAND_ANY:
            return [(p,) for p in self.alive if self.players[p].get("hand_count", 0) > 0]
        if t == T_ONE_TO_TWO_OTHER:
            out: list[tuple[str, ...]] = [(p,) for p in others]
            out += [(a, b) for i, a in enumerate(others) for b in others[i + 1:]]
            return out
        if t == T_BORROW_SWORD:
            out = []
            for a in others:
                if not self._weapon_of(a):
                    continue
                for b in self.others_alive():
                    if b == a:
                        continue
                    if can_reach(self.topology, self.alive, a, b, self.players, self.registry):
                        out.append((a, b))
            return out
        raise RuleError(f"未知目标模板 {t!r}（§24）")

    def slash_target_limit(self) -> int:
        """【杀】可指定目标数上限：默认 1；方天画戟且杀为最后手牌时 +2。"""
        limit = 1
        for inst in self.players[self.actor].get("equipment", []) or []:
            cid = inst.get("card_def_id")
            if cid and self.registry.require_card(cid).get("attack_range") == 4 \
                    and "可额外指定至多两个目标" in self.registry.require_card(cid)["official_text"]:
                if len(self.hand) == 1:
                    limit += 2
        return limit

    def slash_can_use(self) -> bool:
        if modifier_active(self.rule_modifiers, "SLASH_UNLIMITED", self.actor):
            return True
        for inst in self.players[self.actor].get("equipment", []) or []:
            cid = inst.get("card_def_id")
            if cid and "无次数限制" in self.registry.require_card(cid)["official_text"]:
                return True
        return self.slash_used < 1


# ------------------------------------------------------------------ 动作构造
def _mk(action_id: str, atype: str, actor: str, **kw: Any) -> dict[str, Any]:
    if atype not in ACTION_TYPES:
        raise RuleError(f"未知动作类型 {atype!r}（§25）")
    a: dict[str, Any] = {"action_id": action_id, "type": atype, "actor": actor}
    for k, v in kw.items():
        if v is not None:
            a[k] = v
    return a


def generate_play_phase_actions(ctx: PlayContext) -> list[dict[str, Any]]:
    """§14：为出牌阶段生成全部合法动作。END_PHASE 恒存在（§14.1）。"""
    out: list[dict[str, Any]] = []
    n = 0

    def nid(tag: str) -> str:
        nonlocal n
        n += 1
        return f"{ctx.actor}:{n:03d}:{tag}"

    for inst in ctx.hand:
        cid = inst.get("card_def_id")
        if not cid:
            raise RuleError(f"手牌实例缺少 card_def_id：{inst!r}")
        spec = ctx._spec(cid)

        if spec.template == T_EQUIP:
            out.append(_mk(nid("equip"), "EQUIP", ctx.actor, card=dict(inst)))
            continue
        if spec.response_only:
            continue  # 闪/无懈可击不可主动使用
        if cid in ("slash", "slash_fire", "slash_thunder") and not ctx.slash_can_use():
            continue
        if cid == "wine" and ctx.wine_used >= 1:
            continue

        # 目标分派（§14）：
        #   群体牌（南蛮/万箭=除你外所有；桃园/五谷=所有）一次指定全部目标；
        #   借刀杀人 = (持武器者 A, A 攻击范围内的 B) 有序对；
        #   铁索 = 单目标 + 双目标两两组合；
        #   其余单目标牌逐个目标生成独立动作；T_SELF 生成 targets=[] 的动作。
        tpl = spec.template
        if tpl in (T_ALL, T_ALL_OTHERS):
            for targets in ctx.legal_targets(spec):
                if not targets:
                    continue
                out.append(_mk(nid("usegroup"), "USE_CARD", ctx.actor,
                               card=dict(inst), targets=list(targets)))
        elif tpl == T_BORROW_SWORD:
            for targets in ctx.legal_targets(spec):
                out.append(_mk(nid("useborrow"), "USE_CARD", ctx.actor,
                               card=dict(inst), targets=list(targets)))
        elif tpl == T_ONE_TO_TWO_OTHER:
            # 原文『对一至两名角色使用』未写「其他」，是否允许指定自己由规则层核定；
            # 当前按「仅其他角色」处理（口径记录在 KNOWN_OPEN_QUESTIONS）。
            for targets in ctx.legal_targets(spec):
                out.append(_mk(nid("use"), "USE_CARD", ctx.actor,
                               card=dict(inst), targets=list(targets)))
        elif cid in ("slash", "slash_fire", "slash_thunder"):
            for t in ctx.slash_targets():
                out.append(_mk(nid("use"), "USE_CARD", ctx.actor,
                               card=dict(inst), targets=[t]))
        else:
            for targets in ctx.legal_targets(spec):
                if targets == () and tpl != T_SELF:
                    continue
                out.append(_mk(nid("use"), "USE_CARD", ctx.actor,
                               card=dict(inst), targets=list(targets)))

        # 【杀】多目标（方天画戟且杀为最后手牌）：需逐个组合分别生成
        if cid in ("slash", "slash_fire", "slash_thunder") and ctx.slash_target_limit() > 1:
            others = ctx.others_alive()
            for k in range(2, ctx.slash_target_limit() + 1):
                for combo in _combos(others, k):
                    if all(ctx.slash_reaches(t) for t in combo):
                        out.append(_mk(nid("slashmulti"), "USE_CARD", ctx.actor,
                                       card=dict(inst), targets=list(combo)))

        if spec.recast:
            out.append(_mk(nid("recast"), "RECAST_CARD", ctx.actor, card=dict(inst)))

    # 可选技能：ACTIVATE_SKILL 与 DECLINE_SKILL 必须成对（§14.1）
    for sid in ctx.optional_skills:
        out.append(_mk(nid("skill"), "ACTIVATE_SKILL", ctx.actor, skill_id=sid))
        out.append(_mk(nid("decline"), "DECLINE_SKILL", ctx.actor, skill_id=sid))

    out.append(_mk(f"{ctx.actor}:end", "END_PHASE", ctx.actor))
    return out


def _combos(items: Sequence[str], k: int) -> list[tuple[str, ...]]:
    if k == 0:
        return [()]
    if len(items) < k:
        return []
    out = []
    for i in range(len(items) - k + 1):
        for rest in _combos(items[i + 1:], k - 1):
            out.append((items[i],) + rest)
    return out


# ------------------------------------------------------------- 响应窗口动作
RESPONSE_CARD_BY_WINDOW: Mapping[str, tuple[str, ...]] = {
    "RESPONSE_DODGE": ("dodge",),
    "RESPONSE_SLASH": ("slash", "slash_fire", "slash_thunder"),
    "RESPONSE_PEACH_DYING": ("peach",),
    "RESPONSE_NULLIFY": ("trick_wuxie",),
    "RESPONSE_NULLIFY_CHAIN": ("trick_wuxie",),
}


def generate_response_actions(actor: str, hand: Sequence[Mapping[str, Any]],
                              window_type: str, response_to: int,
                              *, registry: Any, rule_specs: Mapping[str, CardRuleSpec] | None = None,
                              extra_declines: Sequence[str] = ()) -> list[dict[str, Any]]:
    """§14.1 响应窗口：可打出的牌 + 必有的拒绝项。"""
    if window_type not in RESPONSE_CARD_BY_WINDOW:
        raise RuleError(f"未知响应窗口 {window_type!r}")
    allowed_defs = set(RESPONSE_CARD_BY_WINDOW[window_type])
    specs = rule_specs or build_rule_specs(registry)
    for d in sorted(allowed_defs):
        if d not in specs:
            raise RuleError(f"响应窗口 {window_type} 引用的牌 {d!r} 不在规则表中（§24）")
    out: list[dict[str, Any]] = []
    n = 0
    for inst in hand:
        if inst.get("card_def_id") in allowed_defs:
            n += 1
            out.append(_mk(f"{actor}:r{n:03d}", "RESPOND_CARD", actor,
                           card=dict(inst), notes=f"response_to={response_to}"))
    for d in extra_declines:
        n += 1
        out.append(_mk(f"{actor}:d{n:03d}", d, actor, notes=f"response_to={response_to}"))
    for d in REQUIRED_DECLINE_BY_WINDOW[window_type]:
        n += 1
        out.append(_mk(f"{actor}:d{n:03d}", d, actor, notes=f"response_to={response_to}"))
    return out


# ------------------------------------------------------------------ 决策窗口
def make_window(decision_owner: str, window_type: str, current_event: int, current_phase: str,
                legal_actions: Sequence[Mapping[str, Any]], *, response_to: int | None = None,
                active_modifiers: Sequence[Mapping[str, Any]] = (),
                deadline: float | None = None) -> dict[str, Any]:
    if not legal_actions:
        raise RuleError(f"{window_type} 窗口没有任何合法动作，必须先修规则生成（§25）")
    assert_decline_present(window_type, legal_actions)
    return {
        "decision_owner": decision_owner,
        "window_type": window_type,
        "current_event": current_event,
        "current_phase": current_phase,
        "response_to": response_to,
        "legal_actions": list(legal_actions),
        "active_modifiers": [
            m.get("rule_modifier", m) for m in active_modifiers
        ],
        "deadline": deadline,
    }


def assert_decline_present(window_type: str, legal_actions: Sequence[Mapping[str, Any]]) -> None:
    """§14.1：能发动就必须同时给出『不发动』，否则报错。"""
    required = REQUIRED_DECLINE_BY_WINDOW.get(window_type, ())
    if not required:
        return
    types = {a["type"] for a in legal_actions}
    if not types & set(required):
        raise RuleError(
            f"{window_type} 缺少一等拒绝动作（需 {required}），实际 {sorted(types)}（§14.1 / §30）"
        )
    if "ACTIVATE_SKILL" in types and "DECLINE_SKILL" not in types:
        raise RuleError(f"{window_type} 出现 ACTIVATE_SKILL 却无 DECLINE_SKILL（§14.1）")


def is_decline(action: Mapping[str, Any]) -> bool:
    return action.get("type") in DECLINE_ACTIONS


# ------------------------------------------------------------------ 动作校验
def check_action(action: Mapping[str, Any], ctx: PlayContext) -> None:
    """执行前合法性复核（对应『程序在执行前检查动作是否合法』）。不合法即抛 RuleError。"""
    atype = action.get("type")
    if atype not in ACTION_TYPES:
        raise RuleError(f"未知动作类型 {atype!r}")
    if action.get("actor") != ctx.actor:
        raise RuleError(f"动作 actor={action.get('actor')!r} 与当前决策者 {ctx.actor!r} 不符")
    if atype == "END_PHASE":
        return
    if atype in DECLINE_ACTIONS:
        return  # 拒绝项恒合法

    card = action.get("card")
    if atype in ("USE_CARD", "EQUIP", "RECAST_CARD") and card is None:
        raise RuleError(f"{atype} 必须给出 card")
    if atype in ("USE_CARD", "RECAST_CARD"):
        cid = card.get("card_def_id")
        spec = ctx._spec(cid)
        if spec.response_only:
            raise RuleError(f"{cid!r}（{spec.name}）不可主动使用")
        if atype == "RECAST_CARD" and not spec.recast:
            raise RuleError(f"{spec.name} 不支持重铸")
        if cid in ("slash", "slash_fire", "slash_thunder") and not ctx.slash_can_use():
            raise RuleError("本回合【杀】已用尽（§14）")
        targets = tuple(action.get("targets") or ())
        legal = ctx.legal_targets(spec)
        if cid in ("slash", "slash_fire", "slash_thunder"):
            if not targets:
                raise RuleError("【杀】必须指定目标")
            if len(targets) > ctx.slash_target_limit():
                raise RuleError(f"【杀】目标数 {len(targets)} 超过上限 {ctx.slash_target_limit()}")
            for t in targets:
                if t not in ctx.others_alive():
                    raise RuleError(f"【杀】目标 {t!r} 非法（须为存活的其他角色）")
                if modifier_active(ctx.rule_modifiers, "CANNOT_BE_SLASH_TARGET", t):
                    raise RuleError(f"{t!r} 不能成为【杀】的目标（规则修正）")
                if not ctx.slash_reaches(t):
                    raise RuleError(f"{t!r} 不在攻击范围内（§14 距离判定）")
            return
        if targets not in legal and not (spec.template == T_SELF and targets == ()):
            raise RuleError(
                f"{spec.name} 目标 {targets} 不合法；合法组合 {[list(x) for x in legal][:8]}"
            )
        return
    if atype == "EQUIP":
        cid = card.get("card_def_id")
        if ctx._spec(cid).template != T_EQUIP:
            raise RuleError(f"{cid!r} 不是装备牌（§14）")
        return
    if atype == "ACTIVATE_SKILL":
        if action.get("skill_id") not in ctx.optional_skills:
            raise RuleError(f"技能 {action.get('skill_id')!r} 不在当前可选技能中（§14.1）")
        return
    raise RuleError(f"当前上下文未实现的动作类型 {atype!r} 的复核（§24 禁止默认放行）")
