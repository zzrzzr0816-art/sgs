"""混合式 Skill Semantic Compiler（§24 / §25 / §29 / §30）。

本模块是「Pattern Parser（确定性 Fast Path）」之外的第二条 IR 生产路径：
把自然语言技能**子句级**地语义编译为 **Candidate IR**，再交给 ``ir_gate`` 的五道
门禁（Schema Validation → Rule Consistency → Reference Validation → Auto Test →
Independent Verification）判定是否升格为 Executable IR。

铁律（开发文档 §24）：
    Skill Text → Semantic Compiler → Candidate IR → 五道门禁 → Executable / Unsupported

严格约束：
1. 本模块**只产出 Candidate IR**；候选阶段 ``CandidateIR.executable`` 恒为 False，
   绝不允许被规则引擎直接使用（§24「禁止 LLM → 直接输出 IR → 直接执行」）。
2. 任何无法**确定映射**的子句一律写入 ``unparsed_clauses``，绝不做猜测性补全
   （§24.2 / §25「禁止静默猜测」）。门禁第 1 项独立验证 ``no_orphan_clause`` 会
   因残留子句而拒绝该候选。
3. 引用（卡牌 / 技能 / 武将）一律经 ``Registry`` 命中后才写入 IR；未命中即不写入，
   由 ``reference_validation`` 兜底（§25 / §30「禁止按字面猜 card_def_id」）。
4. 与 Pattern Parser 共用 ``skill_ir.strip_skill_prefixes`` / ``normalize_text`` 与
   **同一 Skill IR Schema**（§24-9「同一 Schema」）。本模块不新增任何 Schema 字段。
5. 置信度（``confidence``）仅作为报告附注，**不参与**任何通过 / 拒绝判定。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from . import primitives as P
from . import skill_ir as S
from .ir_gate import CandidateIR, GateReport, render_batch, run_gate, run_gate_batch
from .registry import Registry

__all__ = [
    "ClauseOut",
    "SemRule",
    "SemCompileResult",
    "SEM_RULES",
    "split_clauses",
    "compile_skill_text",
    "compile_and_gate",
    "compile_batch_and_gate",
    "render_compile_batch",
]


# ----------------------------------------------------------------- 子句切分
# 与 skill_ir._DIAG_SPLIT 口径一致（normalize_text 已把 ；→; ，→, ）。
_CLAUSE_SPLIT = re.compile(r"[。;,；]")
# 单个子句内部还可能并列多个效果（「弃置两张牌并防止之」）——按连接词再切一层。
_SUB_SPLIT = re.compile(r"然后|并(?=[你令弃摸获受到回复失去跳过将选减增视为当打])")


def split_clauses(body: str) -> list[str]:
    """技能正文 → 子句列表（先按句读切，再按并列连接词切）。"""
    out: list[str] = []
    for part in _CLAUSE_SPLIT.split(body):
        part = part.strip()
        if not part:
            continue
        for sub in _SUB_SPLIT.split(part):
            sub = sub.strip().lstrip("则且并")
            if sub:
                out.append(sub)
    return out


# ----------------------------------------------------------------- 语义规则
@dataclass
class ClauseOut:
    """单条子句的语义编译结果。

    role 取值：
        TRIGGER   开辟/切换当前 trigger（含 on_event / timing / usage_limit / phase 条件）
        EFFECT    追加到当前 trigger.effects
        COST      追加到当前 trigger.cost
        CONDITION 与当前 trigger.condition 做 AND
        TARGET    设置当前 trigger.target_constraint
        MODIFIER  修改技能级 activation / kind
    unparsed 非空表示该子句**无法确定映射**（整体走 Unsupported）。
    """

    role: str
    payload: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    unparsed: str | None = None


Handler = Callable[["_State", str, "re.Match[str]"], ClauseOut]


@dataclass(frozen=True)
class SemRule:
    name: str
    role: str
    regex: re.Pattern[str]
    handler: Handler
    note: str = ""


def _rx(p: str) -> re.Pattern[str]:
    return re.compile(p)


# --------------------------------------------------- 数值 / 阶段 / 条件工具
_NUM_CN = r"\d+|[一二两三四五六七八九十]+"
_PHASE_CN: Mapping[str, str] = {
    "准备": "PREPARE", "判定": "JUDGE", "摸牌": "DRAW",
    "出牌": "PLAY", "弃牌": "DISCARD", "结束": "FINISH",
}


def _num(tok: str | None) -> int | None:
    """把中文/阿拉伯数字转 int；无法确定返回 None（禁止猜测）。"""
    if tok is None:
        return None
    return S.try_cn_num(tok.strip())


def _amount(effects_num: int | None, raw: str) -> dict[str, Any]:
    """字面量 → amount；非字面量（X / 等量）→ amount_expr。"""
    if effects_num is not None:
        return {"amount": effects_num}
    return {"amount_expr": raw}


def _who_target(who: str | None) -> tuple[str, dict[str, Any] | None]:
    """从『令 X …』的 X 推断效果目标与 target_constraint。"""
    if not who:
        return S.SELF, None
    w = who.strip()
    if w in ("你", "自己"):
        return S.SELF, None
    include_self = not any(k in w for k in ("其他角色", "你以外", "其他"))
    tc = S.target_constraint(min_targets=1, max_targets=1, include_self=include_self)
    return S.TARGET, tc


# --------------------------------------------------------------- TRIGGER 规则
def _t_phase_limit(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    n = _num(m.group("n"))
    if n is None:
        return ClauseOut("TRIGGER", unparsed=f"阶段限次无法解析：{clause!r}")
    ph = _PHASE_CN[m.group("ph")]
    return ClauseOut("TRIGGER", {
        "on_event": "PHASE_START", "timing": "DURING",
        "condition": S.phase_is(ph),
        "usage_limit": S.usage_limit("PHASE", n),
        "activation": "OPTIONAL", "kind": "ACTIVE",
        "target_constraint": S.target_constraint(include_self=True),
    }, note=f"{m.group('ph')}阶段限{n}次")


def _t_phase(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    ph = _PHASE_CN[m.group("ph")]
    return ClauseOut("TRIGGER", {
        "on_event": "PHASE_START", "timing": "DURING",
        "condition": S.phase_is(ph),
    }, note=f"{m.group('ph')}阶段触发")


def _t_turn(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    ev = "TURN_START" if m.group("which") == "开始" else "TURN_END"
    return ClauseOut("TRIGGER", {"on_event": ev, "timing": "DURING"}, note=f"回合{m.group('which')}")


def _t_usage(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    n = _num(m.group("n"))
    if n is None:
        return ClauseOut("TRIGGER", unparsed=f"限次无法解析：{clause!r}")
    scope = "TURN" if m.group("scope") == "回合" else "ROUND"
    return ClauseOut("TRIGGER", {"usage_only": True,
                                 "usage_limit": S.usage_limit(scope, n)},
                     note=f"每{m.group('scope')}限{n}次")


def _t_hurt(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    timing = "AFTER" if (m.group("t") or "后") == "后" else "BEFORE"
    payload: dict[str, Any] = {"on_event": "DAMAGE", "timing": timing}
    mid = m.group("mid") or ""
    n = _num(re.sub(r"[^0-9一二两三四五六七八九十]", "", mid) or None)
    if n is not None:
        payload["effect_amount"] = n
        payload["condition"] = S.EQ("event.damage_amount", n)
    if "锦囊牌" in mid:
        payload["condition"] = S.AND(payload.get("condition") or S.ALWAYS(),
                                     S.EQ("event.damage_card_type", "TRICK"))
    elif "基本牌" in mid:
        payload["condition"] = S.AND(payload.get("condition") or S.ALWAYS(),
                                     S.EQ("event.damage_card_type", "BASIC"))
    return ClauseOut("TRIGGER", payload, note="受到伤害触发")


def _t_when_use(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("TRIGGER", {"on_event": "CARD_USE_DECLARED", "timing": "AFTER",
                                 "outer_turn": bool(m.group("outer"))}, note="使用牌触发")


def _t_when_play(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("TRIGGER", {"on_event": "CARD_RESPONDED", "timing": "AFTER",
                                 "outer_turn": bool(m.group("outer"))}, note="打出牌触发")


def _t_when_use_or_play(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("TRIGGER", {"on_event": "CARD_USE_DECLARED", "timing": "AFTER",
                                 "outer_turn": bool(m.group("outer")),
                                 "also_event": "CARD_RESPONDED"}, note="使用或打出触发")


def _t_lose(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("TRIGGER", {"on_event": "CARD_MOVED", "timing": "AFTER"},
                     note="失去牌触发")


def _t_become_target(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("TRIGGER", {"on_event": "BECOME_TARGET", "timing": "AFTER"},
                     note="成为目标触发")


def _t_other_target_you(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("TRIGGER", {"on_event": "TARGET_CONFIRMED", "timing": "AFTER",
                                 "condition": S.EQ("event.target", S.SELF)},
                     note="其他角色指定你为目标")


def _t_simple(ev: str, timing: str = "AFTER") -> Handler:
    def _h(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
        return ClauseOut("TRIGGER", {"on_event": ev, "timing": timing}, note=f"{ev} 触发")
    return _h


# ---------------------------------------------------------------- EFFECT 规则
def _e_draw_n(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    tok = m.group("n")
    if "任意" in tok:
        return ClauseOut("EFFECT", {"prim": S.draw(S.SELF, None, quantity="任意张")})
    n = _num(tok)
    if n is None:
        return ClauseOut("EFFECT", {"prim": S.draw(S.SELF, None, quantity=tok)})
    return ClauseOut("EFFECT", {"prim": S.draw(S.SELF, n)})


def _e_draw_eq(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("EFFECT", {"prim": S.draw(S.SELF, None, quantity="等量")})


def _e_draw_x(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("EFFECT", {"prim": S.draw(S.SELF, None, quantity="X")})


def _e_discard_hand(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    tok = m.group("n")
    if "任意" in tok:
        return ClauseOut("EFFECT", {"prim": S.discard_hand(S.SELF, None, quantity="任意张")})
    n = _num(tok)
    if n is None:
        return ClauseOut("EFFECT", {"prim": S.discard_hand(S.SELF, None, quantity=tok)})
    return ClauseOut("EFFECT", {"prim": S.discard_hand(S.SELF, n)})


def _e_discard_any(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    # 『弃置N张牌』未指明区域（手牌 / 装备区）——Schema 的 ZoneMutation 需单一 zone_from，
    # 不能表达「手牌或装备区」的析取；按 §25 不做猜测，整体走 Unsupported。
    return ClauseOut("EFFECT", unparsed=f"弃置牌未指定区域（手牌/装备区），Schema 无法表达析取：{clause!r}")


def _e_recover(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    n = _num(m.group("n"))
    if n is None:
        return ClauseOut("EFFECT", unparsed=f"回复量无法解析：{clause!r}")
    tgt, tc = _who_target(m.group("who"))
    return ClauseOut("EFFECT", {"prim": S.recover(tgt, n), "target_constraint": tc})


def _e_hploss(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    n = _num(m.group("n"))
    if n is None:
        return ClauseOut("EFFECT", unparsed=f"失去体力量无法解析：{clause!r}")
    tgt, tc = _who_target(m.group("who"))
    return ClauseOut("EFFECT", {"prim": S.hp_change(tgt, -n, cause="HP_LOSS"),
                                "target_constraint": tc})


def _e_damage_to(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    tgt, tc = _who_target(m.group("who"))
    tok = m.group("n")
    n = _num(tok)
    if n is None:
        prim = S.hp_change(tgt, None, amount_expr=tok, cause="DAMAGE")
    else:
        prim = S.damage(tgt, n)
    nature = None
    if "火焰" in clause:
        nature = "FIRE"
    elif "雷电" in clause:
        nature = "THUNDER"
    if nature is not None:
        prim["value"]["damage_nature"] = nature
    return ClauseOut("EFFECT", {"prim": prim, "target_constraint": tc})


def _e_prevent(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    return ClauseOut("EFFECT", {"prim": S.rule_mod("DAMAGE_PREVENT", "FORCE"),
                                "duration": "THIS_EVENT"}, note="防止伤害")


def _e_maxhp(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    sign = -1 if "减" in m.group("dir") else 1
    n = _num(m.group("n")) or 1
    return ClauseOut("EFFECT", {"prim": S.rule_mod("MAX_HP_MODIFY", "MODIFY",
                                                   value=sign * n, target=S.SELF,
                                                   duration="PERMANENT"),
                                "duration": "PERMANENT"}, note="体力上限修正")


def _e_gain_skill(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    name = m.group("name").strip()
    reg = st.registry
    if reg is None:
        return ClauseOut("EFFECT", unparsed=f"获得技能需 Registry 校验：{clause!r}")
    hits = reg.skill_by_name.get(name, [])
    if len(hits) != 1:
        return ClauseOut("EFFECT", unparsed=(
            f"获得技能『{name}』引用不唯一（命中 {len(hits)} 条）——"
            f"按 §25/§30 不做猜测：{clause!r}"))
    sid = hits[0]["skill_id"]
    prim = P.skill_mutation("ADD", S.SELF, sid, source=st.skill_id, duration="PERMANENT")
    return ClauseOut("EFFECT", {"prim": prim, "kind": "AWAKEN"},
                     note=f"获得技能 {name}({sid})")


_E_GAIN_ZONE: Mapping[str, str] = {
    "手牌": "HAND", "装备区": "EQUIPMENT", "判定区": "JUDGEMENT",
}


def _e_gain_card(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    zone_txt = m.group("zone") or ""
    zone = None
    for k, v in _E_GAIN_ZONE.items():
        if k in zone_txt:
            zone = v
            break
    if zone is None:
        return ClauseOut("EFFECT", unparsed=(
            f"『获得…一张牌』未指明来源区域（手牌/装备区），Schema 无区域析取表达：{clause!r}"))
    prim = S.gain_card(S.SELF, count=1, zone_from=zone)
    return ClauseOut("EFFECT", {"prim": prim}, note=f"获得 {zone} 一张牌")


def _e_gain_this(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    prim = S.gain_card(S.SELF, count=1, zone_from="JUDGEMENT")
    return ClauseOut("EFFECT", {"prim": prim}, note="获得此判定牌")


def _e_skip_phase(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    lst = m.group("list")
    phases = [cn for cn in _PHASE_CN if cn in lst]
    if not phases:
        return ClauseOut("EFFECT", unparsed=f"跳过阶段未识别：{clause!r}")
    prims = [P.phase_mutation("SKIP", _PHASE_CN[cn]) for cn in phases]
    return ClauseOut("EFFECT", {"prims": prims}, note=f"跳过 {lst}")


def _e_treat_virtual(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    src = m.group("src")
    virt = m.group("virt").strip("【】")
    usage = "EITHER_USE_OR_PLAY" if "使用或打出" in clause else (
        "USE" if "使用" in clause else ("PLAY" if "打出" in clause else None))
    try:
        filt, why = S._parse_card_filter(st.ctx, src)
        if filt is None:
            return ClauseOut("EFFECT", unparsed=f"转化来源无法归一（{why}）：{clause!r}")
        virt_id = st.ctx.card_id(virt)
    except S.SkillIRError:
        return ClauseOut("EFFECT", unparsed=f"转化引用未命中 Registry：{clause!r}")
    vc = {"virtual_name": virt, "card_def_id": virt_id, "inherit_from_physical": True,
          "source_filter": filt,
          "transformation_source": {"kind": "SKILL", "source_id": st.skill_id}}
    prim = P.ir_transformation(source_filter=filt, virtual_card=vc,
                               transformation_source=st.skill_id, usage=usage)
    return ClauseOut("EFFECT", {"prim": prim}, note=f"{src} 当【{virt}】")


# ------------------------------------------------------------- CONDITION 规则
_CMP_MAP: Mapping[str, str] = {
    "不小于": "GTE", "不大于": "LTE", "大于": "GT", "小于": "LT", "等于": "EQ",
    "不为": "NEQ", "为": "EQ", "是": "EQ",
}
_VALUE_CN: Mapping[str, str] = {"火焰伤害": "FIRE", "雷电伤害": "THUNDER", "普通伤害": "NORMAL"}


def _c_cond(st: "_State", clause: str, m: re.Match[str]) -> ClauseOut:
    body = m.group("body").strip().rstrip("的话")
    for cn, en in _VALUE_CN.items():
        if cn in body:
            return ClauseOut("CONDITION", {
                "cond": S.EQ("event.damage_nature", en),
                "duration": "THIS_EVENT"}, note=f"伤害属性={en}")
    for op_cn, op in _CMP_MAP.items():
        if op_cn in body:
            left, _, right = body.partition(op_cn)
            left, right = left.strip(), right.strip().strip("\"“”'‘’")
            if not left or not right:
                break
            rn = _num(right)
            value: Any = rn if rn is not None else right
            return ClauseOut("CONDITION", {
                "cond": S.condition(op, path=left, value=value)}, note=f"{left} {op_cn} {right}")
    if "体力" in body and ("体力上限" in body or "体力值" in body):
        return ClauseOut("CONDITION", unparsed=(
            f"体力类条件缺少可比较字段/阈值，Schema 需显式 path+value：{clause!r}"))
    return ClauseOut("CONDITION", unparsed=f"条件子句无法归一为 Condition DSL：{clause!r}")


# ---------------------------------------------------------------- 规则注册表
SEM_RULES: list[SemRule] = [
    # --- TRIGGER ---
    SemRule("phase_limit", "TRIGGER",
            _rx(rf"^(?P<ph>出牌|结束|准备|摸牌|弃牌|判定)阶段限(?P<n>{_NUM_CN})次$"),
            _t_phase_limit, "出牌阶段限N次"),
    SemRule("phase", "TRIGGER",
            _rx(r"^(?P<ph>出牌|结束|准备|摸牌|弃牌|判定)阶段(?:开始)?时?$"),
            _t_phase, "阶段触发"),
    SemRule("turn", "TRIGGER", _rx(r"^回合(?P<which>开始|结束)时?$"), _t_turn, "回合起止"),
    SemRule("usage_turn", "TRIGGER",
            _rx(rf"^每(?P<scope>回合|轮)限(?P<n>{_NUM_CN})次$"), _t_usage, "频率限制"),
    SemRule("hurt", "TRIGGER",
            _rx(r"^当你受到(?P<mid>.*?)伤害(?P<t>后|时)?$"), _t_hurt, "受到伤害"),
    SemRule("when_use_or_play", "TRIGGER",
            _rx(r"^当你(?P<outer>于回合外)?使用或打出(?P<what>.+?)(?:时|后)$"),
            _t_when_use_or_play, "使用或打出"),
    SemRule("when_use", "TRIGGER",
            _rx(r"^当你(?P<outer>于回合外)?使用(?P<what>.+?)(?:时|后)$"), _t_when_use, "使用牌"),
    SemRule("when_play", "TRIGGER",
            _rx(r"^当你(?P<outer>于回合外)?打出(?P<what>.+?)(?:时|后)$"), _t_when_play, "打出牌"),
    SemRule("lose", "TRIGGER",
            _rx(r"^当(?P<who>你|一名角色|其他角色)失去(?P<what>.+?)(?:时|后)$"), _t_lose, "失去牌"),
    SemRule("become_target", "TRIGGER",
            _rx(r"^当你成为(?P<what>.+?)的?目标(?:后|时)?$"), _t_become_target, "成为目标"),
    SemRule("other_target_you", "TRIGGER",
            _rx(r"^当其他角色使用牌指定你为目标(?:后|时)?$"), _t_other_target_you, "被指定为目标"),
    SemRule("draw_when", "TRIGGER", _rx(r"^当你摸牌时$"), _t_simple("DRAW_CARDS"), "摸牌触发"),
    SemRule("judge_after", "TRIGGER", _rx(r"^当你的判定牌生效后$"),
            _t_simple("JUDGE_RESULT"), "判定牌生效后"),
    SemRule("judge_before", "TRIGGER", _rx(r"^当一名角色的判定牌生效前$"),
            _t_simple("JUDGE_START", "BEFORE"), "判定牌生效前"),
    SemRule("death", "TRIGGER", _rx(r"^当你死亡时$"), _t_simple("DEATH"), "死亡触发"),
    SemRule("game_start", "TRIGGER", _rx(r"^游戏开始时$"), _t_simple("GAME_START"), "游戏开始"),
    # --- CONDITION ---
    SemRule("cond_ruo", "CONDITION", _rx(r"^(?:若|如果)(?P<body>.+)$"), _c_cond, "条件从句"),
    # --- EFFECT ---
    SemRule("draw_x", "EFFECT", _rx(r"^摸X张牌$"), _e_draw_x, "摸X张"),
    SemRule("draw_eq", "EFFECT", _rx(r"^摸等量(?:的)?牌$"), _e_draw_eq, "摸等量"),
    SemRule("draw_n", "EFFECT",
            _rx(rf"^(?:你可以)?摸(?P<n>{_NUM_CN}|任意张)张牌$"), _e_draw_n, "摸N张"),
    SemRule("discard_hand", "EFFECT",
            _rx(rf"^(?:你可以)?弃置(?P<n>{_NUM_CN}|任意张)张手牌$"), _e_discard_hand, "弃置手牌"),
    SemRule("discard_any", "EFFECT",
            _rx(rf"^(?:你可以)?弃置(?P<n>{_NUM_CN}|任意张)张牌$"), _e_discard_any, "弃置牌(区域未知)"),
    SemRule("recover", "EFFECT",
            _rx(rf"^(?:然后)?(?:令(?P<who>.+?))?回复(?P<n>{_NUM_CN})点体力$"),
            _e_recover, "回复体力"),
    SemRule("hploss", "EFFECT",
            _rx(rf"^(?:然后)?(?:令(?P<who>.+?))?失去(?P<n>{_NUM_CN})点体力$"),
            _e_hploss, "失去体力"),
    SemRule("damage_to", "EFFECT",
            _rx(rf"^(?:然后)?令(?P<who>.+?)受到(?P<n>{_NUM_CN})点伤害$"), _e_damage_to, "令其受伤"),
    SemRule("prevent", "EFFECT", _rx(r"^(?:则)?防止(?:此伤害|之)?$"), _e_prevent, "防止伤害"),
    SemRule("maxhp", "EFFECT",
            _rx(rf"^(?:然后)?你?(?P<dir>减少?|增加?)(?P<n>{_NUM_CN})点体力上限$"), _e_maxhp, "体力上限"),
    SemRule("gain_skill", "EFFECT",
            _rx(r"^(?:然后)?你?获得技能(?:【|\[|〔)(?P<name>[^】\]〕]+)(?:】|\]|〕)$"),
            _e_gain_skill, "获得技能"),
    SemRule("gain_this", "EFFECT", _rx(r"^(?:你可以)?获得此牌$"), _e_gain_this, "获得此牌"),
    SemRule("gain_card", "EFFECT",
            _rx(r"^(?:你可以)?获得(?P<who>你|其|一名角色|其他角色|伤害来源)?的?"
                r"(?P<zone>手牌|装备区里)?(?:一|1)张牌$"),
            _e_gain_card, "获得一张牌(需区域)"),
    SemRule("skip_phase", "EFFECT", _rx(r"^(?:你可以)?跳过(?P<list>.+?)阶段$"),
            _e_skip_phase, "跳过阶段"),
    SemRule("treat_virtual", "EFFECT",
            _rx(r"^(?:你可以)?将(?P<src>.+?)当(?P<virt>【[^】]+】)(?:使用或打出|使用|打出)$"),
            _e_treat_virtual, "手牌转化"),
]


# --------------------------------------------------------------- 编译状态机
@dataclass
class _State:
    skill_id: str
    ctx: S.Ctx
    registry: Registry | None
    activation: str | None = None
    kind: str | None = None
    triggers: list[dict[str, Any]] = field(default_factory=list)
    cur: dict[str, Any] | None = None
    unparsed: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)

    # -- trigger 生命周期 --
    def _flush(self) -> None:
        cur = self.cur
        self.cur = None
        if cur is None:
            return
        if not cur.get("effects"):
            src = cur.get("_src", "")
            self.unparsed.append(f"{src}（该触发未产出任何效果）")
            return
        conds = cur.get("conds", [])
        cond = S.AND(*conds) if conds else S.ALWAYS()
        kw: dict[str, Any] = {"condition": cond, "effects": cur["effects"],
                              "timing": cur.get("timing", "AFTER")}
        if cur.get("cost"):
            kw["cost"] = cur["cost"]
        if cur.get("usage_limit"):
            kw["usage_limit"] = cur["usage_limit"]
        if cur.get("duration"):
            kw["duration"] = cur["duration"]
        if cur.get("target_constraint"):
            kw["target_constraint"] = cur["target_constraint"]
        # 「使用或打出」等并列事件：同一组 effects 分别挂到 each on_event（各自独立 trigger）。
        for ev in [cur["on_event"], *cur.get("also_events", [])]:
            try:
                self.triggers.append(S.trigger(ev, **kw))
            except S.SkillIRError as exc:
                self.unparsed.append(f"{cur.get('_src','')}（trigger 构造失败：{exc}）")

    def _ensure_trigger(self) -> dict[str, Any]:
        if self.cur is None:
            self.cur = {"on_event": "GAME_START", "timing": "AFTER",
                        "effects": [], "cost": [], "conds": [], "_src": ""}
        return self.cur


def _apply(st: _State, clause: str) -> None:
    for rule in SEM_RULES:
        m = rule.regex.fullmatch(clause)
        if not m:
            continue
        try:
            out = rule.handler(st, clause, m)
        except S.SkillIRError as exc:
            st.unparsed.append(f"{clause}（规则 {rule.name} 触发 §25 错误：{exc}）")
            return
        except P.PrimitiveError as exc:
            st.unparsed.append(f"{clause}（规则 {rule.name} 原语错误：{exc}）")
            return
        if out.unparsed:
            st.unparsed.append(out.unparsed)
            return
        _apply_out(st, clause, rule, out)
        return
    st.unparsed.append(f"{clause}（无匹配语义规则，未做猜测）")


def _apply_out(st: _State, clause: str, rule: SemRule, out: ClauseOut) -> None:
    role, pl = out.role, out.payload
    if role == "TRIGGER":
        if pl.get("usage_only"):
            cur = st._ensure_trigger()
            cur["usage_limit"] = pl["usage_limit"]
            st.evidence.append(f"[{rule.name}] {clause} → 频率限制")
            return
        st._flush()
        cur = st._ensure_trigger()
        cur["on_event"] = pl["on_event"]
        cur["timing"] = pl.get("timing", "AFTER")
        cur["_src"] = clause
        if pl.get("condition"):
            cur["conds"].append(pl["condition"])
        if pl.get("usage_limit"):
            cur["usage_limit"] = pl["usage_limit"]
        if pl.get("outer_turn"):
            cur["conds"].append(S.NEQ("event.turn_owner", S.SELF))
        if pl.get("activation") and not st.activation:
            st.activation = pl["activation"]
        if pl.get("kind") and not st.kind:
            st.kind = pl["kind"]
        if pl.get("target_constraint") and not cur.get("target_constraint"):
            cur["target_constraint"] = pl["target_constraint"]
        if pl.get("effect_amount") is not None:
            cur["_hurt_amount"] = pl["effect_amount"]
        st.evidence.append(f"[{rule.name}] {clause} → {pl['on_event']}")
        if pl.get("also_event"):
            cur.setdefault("also_events", []).append(pl["also_event"])
            st.evidence.append(f"[{rule.name}] {clause} ⊕ {pl['also_event']}")
        return

    if role == "CONDITION":
        cur = st._ensure_trigger()
        if pl.get("cond"):
            cur["conds"].append(pl["cond"])
        if pl.get("duration") and not cur.get("duration"):
            cur["duration"] = pl["duration"]
        st.evidence.append(f"[{rule.name}] {clause} → condition")
        return

    if role == "EFFECT":
        cur = st._ensure_trigger()
        if pl.get("target_constraint") and not cur.get("target_constraint"):
            cur["target_constraint"] = pl["target_constraint"]
        if pl.get("kind") and not st.kind:
            st.kind = pl["kind"]
        if pl.get("duration"):
            cur["duration"] = pl["duration"]
        prims: list[dict[str, Any]] = []
        if pl.get("prim"):
            prims.append(pl["prim"])
        prims.extend(pl.get("prims", []))
        for prim in prims:
            if st.ctx is not None and _is_discard_cost(prim, clause):
                cur["cost"].append(prim)
            else:
                cur["effects"].append(prim)
        st.evidence.append(f"[{rule.name}] {clause} → effect×{len(prims)}")
        return

    st.unparsed.append(f"{clause}（规则 {rule.name} 产出未知 role={role}）")


def _is_discard_cost(prim: Mapping[str, Any], clause: str) -> bool:
    """『你可以弃置…』作为支付成本；否则作为效果。"""
    return (prim.get("kind") == "ZoneMutation"
            and (prim.get("value") or {}).get("subtype") == "DISCARD"
            and "可以" in clause)


# ------------------------------------------------------------------ 组装与导出
def _resolve_activation(text: str, locked: bool, hint: str | None) -> str:
    """activation 的确定性判定（对接独立验证第 3 项 activation_completeness）。

    - 锁定技 ⇒ LOCKED / COMPULSORY（绝不降级为 OPTIONAL）；
    - 『必须 / 强制』⇒ COMPULSORY；
    - 其余可选技能 ⇒ OPTIONAL。
    """
    if locked or "锁定技" in text:
        return "COMPULSORY" if ("必须" in text or "强制" in text) else "LOCKED"
    if "必须" in text or "强制" in text:
        return "COMPULSORY"
    if hint:
        return hint
    return "OPTIONAL"


def _resolve_kind(prefix_kind: str | None, hint: str | None) -> str | None:
    return hint or prefix_kind


@dataclass
class SemCompileResult:
    """Semantic Compiler 的单技能产物：**Candidate IR**（绝不可执行）。

    ``candidate.executable`` 恒为 False；升格为 Executable IR 必须经 ``ir_gate`` 五道门禁。
    """

    skill_id: str
    candidate: CandidateIR
    unparsed_clauses: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    note: str = ""
    confidence: float | None = None
    elapsed_ms: float = 0.0

    @property
    def has_ir(self) -> bool:
        return self.candidate.ir is not None

    def to_json(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "has_ir": self.has_ir,
            "executable": False,
            "confidence": self.confidence,
            "confidence_used_for_decision": False,
            "unparsed_clauses": list(self.unparsed_clauses),
            "evidence": list(self.evidence),
            "note": self.note,
            "elapsed_ms": round(self.elapsed_ms, 4),
            "candidate_ir": self.candidate.ir,
        }

    def render(self) -> str:
        head = "CANDIDATE-IR" if self.has_ir else "NO-IR(Unsupported)"
        lines = [
            f"[SEM {head}] {self.skill_id}｜未映射子句 {len(self.unparsed_clauses)}｜"
            f"置信度 {self.confidence if self.confidence is not None else '-'}（不参与判定）"
        ]
        for e in self.evidence:
            lines.append(f"  · {e}")
        for u in self.unparsed_clauses:
            lines.append(f"  ! 未映射：{u}")
        return "\n".join(lines)


def compile_skill_text(skill_id: str, text: str, *, skill_name: str | None = None,
                       registry: Registry | None = None,
                       confidence: float | None = None) -> SemCompileResult:
    """技能原文 → Candidate IR（子句级语义编译）。

    严格约束：
    - 只产出 Candidate IR（``CandidateIR.executable`` 恒 False），绝不直接可执行；
    - 任何无法**确定映射**的子句写入 ``unparsed_clauses``，此时**不产出 IR**（§24.2 禁止猜测）；
    - 与 Pattern Parser 共用 ``normalize_text`` / ``strip_skill_prefixes`` / 同一 Schema。
    """
    import time
    t0 = time.perf_counter()

    text_n = S.normalize_text(text)
    bare = text_n.rstrip(S._TRAILING_PUNCT).strip()
    body, kind_from_prefix, locked = S.strip_skill_prefixes(bare)

    if not body:
        cand = CandidateIR(skill_id=skill_id, raw_text=text, ir=None, source="SEMANTIC",
                           confidence=confidence,
                           unparsed_clauses=[bare] if bare else [],
                           note="剥离技能类别前缀后正文为空，无可编译内容")
        return SemCompileResult(skill_id, cand, list(cand.unparsed_clauses),
                                note=cand.note, confidence=confidence,
                                elapsed_ms=(time.perf_counter() - t0) * 1000.0)

    ctx = S.Ctx(skill_id=skill_id, skill_name=skill_name or "", raw_text=text,
                registry=registry, is_locked=locked, kind_from_prefix=kind_from_prefix)
    st = _State(skill_id=skill_id, ctx=ctx, registry=registry)

    for clause in split_clauses(body):
        _apply(st, clause)
    st._flush()

    unparsed = list(st.unparsed)
    evidence = list(st.evidence)
    ir: dict[str, Any] | None = None
    note = ""

    if unparsed:
        note = (f"存在 {len(unparsed)} 条无法确定映射的子句，按 §24.2/§25 输出 Unsupported"
                f"（禁止猜测性补全）")
    elif not st.triggers:
        note = "正文未产出任何 trigger"
        unparsed.append("未产出任何 trigger（正文无有效语义子句）")
    else:
        activation = _resolve_activation(text_n, locked, st.activation)
        skill_kind = _resolve_kind(kind_from_prefix, st.kind)
        try:
            ir = S.skill_ir(skill_id, activation, st.triggers, skill_kind=skill_kind,
                            skill_name=skill_name, raw_text=text, parse_confidence="PARTIAL")
        except S.SkillIRError as exc:
            ir = None
            note = f"组装 IR 时触发 §25 错误：{exc}"
            unparsed.append(note)
        except P.PrimitiveError as exc:
            ir = None
            note = f"组装 IR 时原语错误：{exc}"
            unparsed.append(note)

    cand = CandidateIR(skill_id=skill_id, raw_text=text, ir=ir, source="SEMANTIC",
                       evidence=evidence, confidence=confidence,
                       unparsed_clauses=unparsed,
                       note=note or f"语义规则命中 {len(evidence)} 条｜时间 {ir and 'ok'}")
    return SemCompileResult(skill_id, cand, unparsed, evidence, note,
                            confidence=confidence,
                            elapsed_ms=(time.perf_counter() - t0) * 1000.0)


def compile_and_gate(skill_id: str, text: str, *, skill_name: str | None = None,
                     registry: Registry | None = None,
                     confidence: float | None = None
                     ) -> tuple[SemCompileResult, GateReport]:
    """Skill Text → Semantic Compiler → Candidate IR → 五道门禁 → EXECUTABLE / Unsupported。"""
    res = compile_skill_text(skill_id, text, skill_name=skill_name, registry=registry,
                             confidence=confidence)
    rep = run_gate(res.candidate, registry=registry)
    return res, rep


def compile_batch_and_gate(items: Sequence[Mapping[str, Any]], *,
                           registry: Registry | None = None
                           ) -> tuple[list[SemCompileResult], list[GateReport]]:
    """批量：items = [{skill_id, text, skill_name?, confidence?}, ...]（保持输入顺序）。"""
    results: list[SemCompileResult] = []
    for it in items:
        results.append(compile_skill_text(
            str(it["skill_id"]), str(it.get("text", "")),
            skill_name=it.get("skill_name"), registry=registry,
            confidence=it.get("confidence")))
    reports = run_gate_batch([r.candidate for r in results], registry=registry)
    return results, reports


def render_compile_batch(results: Sequence[SemCompileResult],
                         reports: Sequence[GateReport]) -> str:
    ok_ir = sum(1 for r in results if r.has_ir)
    passed = sum(1 for r in reports if r.passed)
    lines = [
        f"语义编译批次：{len(results)} 条｜产出 Candidate IR {ok_ir}｜"
        f"EXECUTABLE {passed}｜REJECTED {len(reports) - passed}"
    ]
    for r, rep in zip(results, reports):
        tag = "EXECUTABLE" if rep.passed else "REJECTED"
        why = "" if rep.passed else f"｜失败 {'/'.join(rep.failed_stages)}"
        lines.append(f"  [{tag}] {r.skill_id}{why}")
    return "\n".join(lines)