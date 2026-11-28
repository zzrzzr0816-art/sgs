# -*- coding: utf-8 -*-
"""§24.2 缺口分类（正式取代旧 ``unsupported_report`` 的「未命中模式＝缺原语」口径）。

路线调整后的硬约束（用户要求 6）：
    **不允许**再把「未命中 ZoneMutation 模式」直接统计为「缺失 ZoneMutation」。
    必须先判断：该机制在现有 §9 原语 / Schema 里**能不能表达**。
      - 能表达、只是 Parser 还没映射   → PARSER_COVERAGE_GAP
      - 确实无法表达（Schema 缺元素）  → IR_CAPABILITY_GAP

四类缺口（用户要求 5）：
    PARSER_COVERAGE_GAP  现有 IR / Schema 能表达，但 Parser 尚不能映射自然语言
    IR_CAPABILITY_GAP    当前原语 / Schema 确实无法表达该机制（须先按 §29 修 Schema）
    AMBIGUOUS_RULE_TEXT  原技能文本本身存在歧义或缺少上下文（禁止猜测，§25/§30）
    REFERENCE_GAP        依赖的卡牌 / 技能 / 武将 / 版本规则缺失

实现原则：
    1. 「能力缺口」只能由**显式声明**的能力缺口线索给出，且该线索声明的 Schema 元素
       必须经 ``_schema_element_exists`` 现场核对——若元素已存在，则自动降级为
       PARSER_COVERAGE_GAP。这样一旦按 §29 扩展 Schema，统计会自动更新，不会说谎。
    2. 默认归类为 PARSER_COVERAGE_GAP（保守方向：不主张能力不足）。
    3. 本模块只做**分类与统计**，绝不构造任何 IR（§24.2 禁止静默猜测）。
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import primitives as P
from . import skill_ir as S
from .registry import Registry

ROOT = Path(__file__).resolve().parents[2]

# ------------------------------------------------------------------ 四类缺口
GAP_PARSER = "PARSER_COVERAGE_GAP"
GAP_CAPABILITY = "IR_CAPABILITY_GAP"
GAP_AMBIGUOUS = "AMBIGUOUS_RULE_TEXT"
GAP_REFERENCE = "REFERENCE_GAP"

GAP_KINDS: tuple[str, ...] = (GAP_PARSER, GAP_CAPABILITY, GAP_AMBIGUOUS, GAP_REFERENCE)

# 技能级主归类优先级：数字越小越优先（信息缺失 > 表达力不足 > 映射不足）
GAP_PRIORITY: Mapping[str, int] = {
    GAP_REFERENCE: 0,
    GAP_AMBIGUOUS: 1,
    GAP_CAPABILITY: 2,
    GAP_PARSER: 3,
}

GAP_LABELS: Mapping[str, str] = {
    GAP_PARSER: "现有 IR/Schema 可表达，Parser 尚未映射（扩展映射层即可，无需改 Schema）",
    GAP_CAPABILITY: "当前原语/Schema 无法表达（须先按 §29 修 Schema 再扩展）",
    GAP_AMBIGUOUS: "技能文本本身歧义或缺上下文（禁止猜测，须人工/官方文本核定）",
    GAP_REFERENCE: "依赖的卡牌/技能/武将/版本规则缺失（须补数据）",
}

# ------------------------------------------------- 能力缺口：显式声明 + 现场核对
# 每项 (线索正则, 所需 Schema 元素, 说明)。第二个字段必须能被 ``_schema_element_exists`` 解析，
# 且**当前不存在**；若某天按 §29 补上该元素，本项会自动降级为 PARSER_COVERAGE_GAP。
CAPABILITY_CUES: tuple[tuple[str, str, str], ...] = (
    (r"拼点",
     "Event.type=CONTEST",
     "拼点需要独立的拼点事件 + 双方点数比较 + 平局处理流程；当前 49 个 Event.type 无对应事件"),
    (r"拼点",
     "Primitive=Contest",
     "拼点需要专门原语（发起方/响应方/点数/结果分支）；§9 十二类原语均无法表达该机制"),
    (r"翻面|横置|重置|连环状态",
     "PlayerState.turned_over",
     "翻面/横置/连环状态在 PlayerState 中无字段；现有原语无法表达「状态倒置」"),
    (r"伤害.{0,8}视为.{0,6}失去体力|即将造成的伤害视为失去体力",
     "RuleModifier.rule=DAMAGE_TO_HP_LOSS",
     "「伤害视为失去体力」需要新的规则名；RuleModifier.rule 受控枚举中不存在等价规则"),
    (r"交换(?:手牌|体力|牌)",
     "Primitive=Swap",
     "双角色资源互换需要原子化的 Swap 原语；用两条 ZoneMutation 无法表达「同时」语义"),
)

# ------------------------------------------------- 可表达线索：断言 PARSER 缺口
# 每项 (线索正则, 声明可表达的 §9 原语/规则名, 说明)。第二字段会与 PRIMITIVE_KINDS 现场核对。
EXPRESSIBLE_CUES: tuple[tuple[str, str, str], ...] = (
    (r"摸.{0,4}牌|摸牌至|将手牌摸至", "ZoneMutation", "摸牌=DRAW_PILE→HAND 的 ZoneMutation（含 amount_expr/quantity 动态量）"),
    (r"弃置|弃.{0,2}张|弃置其", "ZoneMutation", "弃牌=HAND/区域→DISCARD_PILE 的 ZoneMutation"),
    (r"交给|给予|交给其他角色", "ZoneMutation", "交给=HAND→HAND 的 ZoneMutation（subtype=GIVE）"),
    (r"获得|收回|拿走", "ZoneMutation", "获得=某区域→HAND 的 ZoneMutation"),
    (r"置于|移入|移出|放入|扣置", "ZoneMutation", "区域移动已有 7 个受控 Zone（Schema 另有 PROCESSING/OUTSIDE_GAME）"),
    (r"亮出|观看|展示|翻开", "ZoneMutation", "亮出/观看=DRAW_PILE→PROCESSING/SPECIAL_ZONE 的 ZoneMutation"),
    (r"重铸", "ZoneMutation", "重铸=HAND→DISCARD_PILE + DRAW_PILE→HAND 两条 ZoneMutation 的组合"),
    (r"随机", "ZoneMutation", "随机获得可用 ZoneMutation 的扩展字段表达（Primitive.value additionalProperties=true）"),
    (r"造成.{0,4}伤害", "ResourceMutation", "伤害=ResourceMutation(HP, cause=DAMAGE)，支持 damage_nature"),
    (r"回复.{0,4}体力", "ResourceMutation", "回复=ResourceMutation(HP, cause=HP_RECOVER)"),
    (r"失去.{0,4}体力", "ResourceMutation", "失去体力=ResourceMutation(HP, cause=HP_LOSS)（与 DAMAGE 语义不同，不得合并）"),
    (r"护甲", "ResourceMutation", "护甲=ResourceMutation(resource=ARMOR)"),
    (r"标记|军略|暴怒|梦魇", "ResourceMutation", "标记=ResourceMutation(resource=MARK/SKILL_RESOURCE)"),
    (r"谋略值|怒气|能量", "ResourceMutation", "资源计数=ResourceMutation(resource=SKILL_RESOURCE/MARK)"),
    (r"体力上限|上限\+|上限-", "RuleModifier", "体力上限=RULENAME MAX_HP_MODIFY / CharacterMutation CHANGE_BASE_MAX_HP"),
    (r"距离|攻击范围", "RuleModifier", "距离/攻击范围=RULE DISTANCE_MODIFY / ATTACK_RANGE_MODIFY"),
    (r"手牌上限", "RuleModifier", "手牌上限=RULE HAND_LIMIT_MODIFY"),
    (r"不能成为|不能被(?:选择|指定)|无法成为", "RuleModifier", "不可被指定=RULE CANNOT_BE_TARGET/CANNOT_BE_SLASH_TARGET/CANNOT_BE_TRICK_TARGET"),
    (r"不能使用|无法使用|不能响应|无法响应|不能被响应", "RuleModifier", "使用/响应限制=RULE CARD_USE_RESTRICTION / RESPONSE_RESTRICTION / SKILL_INVALID"),
    (r"防止.{0,4}伤害|防止之", "RuleModifier", "防止伤害=RULE DAMAGE_PREVENT"),
    (r"伤害\+|伤害-|伤害值", "RuleModifier", "伤害值修正=RULE DAMAGE_VALUE_MODIFY"),
    (r"限一次|限\d+次|每回合|每轮|每阶段|第.{0,2}次", "RuleModifier", "次数限制=UsageLimit(scope,count) / RULE USAGE_COUNT_MODIFY / SKILL_USAGE_LIMIT"),
    (r"额外指定|目标数|目标上限", "RuleModifier", "目标数修正=RULE TARGET_COUNT_MODIFY / SLASH_TARGET_LIMIT"),
    (r"视为|当作|当做|转化|用.{0,6}当", "Transformation", "牌转化=Transformation（§9.9 六项保留）"),
    (r"视为你装备|视为装备着", "Transformation", "虚拟装备=Transformation + Zone EQUIPMENT"),
    (r"跳过.{0,4}阶段|额外.{0,4}(?:回合|阶段)|增加.{0,4}阶段|执行一个额外", "PhaseMutation", "阶段变更=PhaseMutation(6 种 movement)"),
    (r"回合开始|回合结束|准备阶段|判定阶段|摸牌阶段|出牌阶段|弃牌阶段|结束阶段", "PhaseMutation", "阶段/回合时机=PhaseMutation + Event(PHASE_START/PHASE_END/TURN_START/TURN_END)"),
    (r"获得.{0,6}技能|失去.{0,6}技能|视为拥有|觉醒|废除", "SkillMutation", "技能增减=SkillMutation(6 种 subtype)"),
    (r"座位|座次|换位", "TopologyMutation", "座位变更=TopologyMutation(SWAP_SEAT/REORDER_SEATS)"),
    (r"变身为|替换|变身|复活|改变性别|变更势力|变更武将|武将牌", "CharacterMutation", "武将变更=CharacterMutation(8 种 mutation_type)"),
    (r"持续|直到|永久|本局|始终|一直", "PersistentEffect", "持续效果=PersistentEffect / Duration（8 个受控取值）"),
    (r"结算|时机|触发|响应|窗口|连锁|依次", "Event", "事件/时机=Event.type（49 个受控事件）"),
    (r"判定", "Event", "判定=Event JUDGE_START/JUDGE_RESULT/JUDGE_OVERRIDE"),
    (r"濒死|死亡|脱离濒死", "Event", "濒死/死亡=Event DYING_CHECK/DYING_ENTERED/RESCUED/DEATH"),
    (r"取消|无效|抵消", "Event", "失效=Event CARD_USE_CANCELLED / NULLIFICATION_CHAIN"),
)

# --------------------------------------------------------- 歧义线索（窄口径）
# 说明：``rules.KNOWN_OPEN_QUESTIONS`` 记录的是 **2v2 规则层** 未决问题（队友距离豁免、
# 借刀杀人目标），与「技能文本本身歧义」无关，故**不**在此复用；技能文本层只认下述三类。
_AMBIG_UNCLOSED_PAREN = re.compile(r"[（(][^）)]*$")
_AMBIG_X_UNDEFINED = re.compile(r"(?<![A-Za-z])X(?![A-Za-z])")
_AMBIG_X_DEFINED = re.compile(r"[（(]?[Xx]\s*(?:为|＝|=|等于)|[Xx]\s*=[^=]|[（(][Xx][^）)]*[）)]")
_AMBIG_PRONOUN = re.compile(r"其|之")
_AMBIG_ANTECEDENT = re.compile(r"角色|武将|牌|技能|区域|你|目标")

_REF_BRACKET = re.compile(r"【([^】]+)】")
# 原始文本层：全角【】＝卡牌引用；半角[]＝技能名/技能类别标签/资源·状态术语/拼音注音。
_FULL_BRACKET = re.compile(r"【([^】]+)】")
_HALF_BRACKET = re.compile(r"\[([^\]]+)\]")
# 纯拉丁/拼音（含声调字母、空格、点）→ 是注音，不是引用。
_PYN_RE = re.compile(r"^[A-Za-z\u00C0-\u024F\u0300-\u036F\s.\-']+$")
# 已知的**非卡牌**游戏术语（资源计数 / 模式 / 状态），命中即不作为引用核查。
_NONCARD_TERMS = frozenset({
    "谋略值", "护甲", "翻面", "逐鹿", "谋弈", "成器",
    "暴怒", "暴戾", "梦魇", "军略", "武库", "承帆", "围", "田", "权", "忍",
})


def _schema_element_exists(spec: str) -> bool:
    """现场核对某个 Schema 元素是否已存在（用于能力缺口线索的自动降级）。"""
    if "=" in spec:
        path, name = spec.split("=", 1)
        try:
            if path == "Event.type":
                return name in S.EVENT_TYPES
            if path == "Condition.op":
                return name in S.CONDITION_OPS
            if path == "RuleModifier.rule":
                return name in S.RULE_NAMES
            if path == "Duration":
                return name in S.DURATION_VALUES
            if path == "Phase":
                return name in S.PHASE_VALUES
            if path == "Zone":
                return name in tuple(S.DEFS["Zone"]["enum"])
            if path.startswith("Primitive"):
                return name in P.PRIMITIVE_KINDS
        except KeyError:  # pragma: no cover - Schema 结构变化时保守返回 False
            return False
        return False
    parts = spec.split(".")
    node: Any = S.DEFS.get(parts[0])
    for p in parts[1:]:
        if not isinstance(node, dict):
            return False
        node = (node.get("properties") or {}).get(p)
    return node is not None


def _compiled_capability() -> list[tuple[re.Pattern[str], str, str]]:
    out: list[tuple[re.Pattern[str], str, str]] = []
    for pat, spec, reason in CAPABILITY_CUES:
        out.append((re.compile(pat), spec, reason))
    return out


def _compiled_expressible() -> list[tuple[re.Pattern[str], str, str]]:
    out: list[tuple[re.Pattern[str], str, str]] = []
    for pat, kind, reason in EXPRESSIBLE_CUES:
        out.append((re.compile(pat), kind, reason))
    return out


_CAPABILITY = _compiled_capability()
_EXPRESSIBLE = _compiled_expressible()


# ------------------------------------------------------------------ 数据载体
@dataclass(frozen=True)
class ClauseVerdict:
    clause: str
    gap: str
    detail: str

    def to_json(self) -> dict[str, Any]:
        return {"clause": self.clause, "gap": self.gap, "detail": self.detail}


@dataclass
class GapRecord:
    skill_id: str
    name: str | None
    general: str | None
    text: str
    primary: str
    categories: list[str]
    verdicts: list[ClauseVerdict] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id, "name": self.name, "general": self.general,
            "text": self.text, "primary": self.primary, "categories": self.categories,
            "verdicts": [v.to_json() for v in self.verdicts],
        }


@dataclass
class GapReport:
    total: int = 0
    unsupported: int = 0
    parsed: int = 0
    counts: Counter = field(default_factory=Counter)
    clause_counts: Counter = field(default_factory=Counter)
    by_kind: dict[str, list[GapRecord]] = field(default_factory=dict)
    coverage: float = 0.0

    def summary(self) -> str:
        parts = [f"{k}={self.counts.get(k, 0)}" for k in GAP_KINDS]
        return (f"技能总数 {self.total}｜PARSED {self.parsed}｜UNSUPPORTED {self.unsupported}｜"
                + "｜".join(parts))

    def to_json(self) -> dict[str, Any]:
        return {
            "spec": "§24.2 四类缺口分类（取代旧 unsupported_report 口径）",
            "total": self.total, "parsed": self.parsed, "unsupported": self.unsupported,
            "coverage": round(self.coverage, 6),
            "gap_counts": {k: self.counts.get(k, 0) for k in GAP_KINDS},
            "gap_labels": dict(GAP_LABELS),
            "clause_level_counts": dict(self.clause_counts.most_common()),
            "records": {k: [r.to_json() for r in self.by_kind.get(k, [])] for k in GAP_KINDS},
        }


# ------------------------------------------------------------------ 分类逻辑
def _split_clauses(body: str) -> list[str]:
    return [c.strip() for c in re.split(r"[。;,；]", body) if c.strip()]


def _extract_raw_refs(text: str) -> list[tuple[str, str]]:
    """从**原始文本**提取方括号 token，保留括号类型（CARD=全角【】，OTHER=半角[]）。"""
    out: list[tuple[str, str]] = []
    for m in _FULL_BRACKET.finditer(text or ""):
        out.append(("CARD", m.group(1).strip()))
    for m in _HALF_BRACKET.finditer(text or ""):
        out.append(("OTHER", m.group(1).strip()))
    return out


def _reference_verdict(clause: str, registry: Registry | None,
                       raw_refs: Sequence[tuple[str, str]] | None = None) -> str | None:
    """牌名 / 技能名 / 武将名引用缺失 → REFERENCE_GAP（§11 版本化规则、§25 引用不完整必须报错）。

    判据（用户要求 6：不得把「未命中模式」直接计成缺口）：
      * 全角【X】＝卡牌引用；X 不在牌库事实 → REFERENCE_GAP。
      * 半角[X]＝技能名 / 技能类别标签（*技）/ 资源·状态术语 / 拼音注音；四者均**不**作为
        卡牌引用核查。仅当 token 既不属于以上、又不同时命中 牌库/技能/武将 事实时，
        才判为「名称型引用缺失」。
    说明：归类统计以**技能为单位**，故 raw_refs 覆盖整条技能文本，只在首个子句上核查一次。
    """
    if registry is None:
        return None
    refs = raw_refs if raw_refs is not None else _extract_raw_refs(clause)
    for kind, name in refs:
        if not name:
            continue
        if name in registry.card_by_name:
            continue
        if name in registry.skill_by_name or name in registry.generals_by_name:
            continue
        if kind == "CARD":
            return f"技能引用的卡牌 {name!r} 不在牌库事实中（data/卡牌数据/cards.json）"
        # 半角括号：非卡牌引用，再排除注音 / 类别标签 / 资源术语
        if _PYN_RE.match(name):
            continue
        if name.endswith("技") or name.endswith("值") or name in _NONCARD_TERMS:
            continue
        return f"技能引用的名称 {name!r} 未在牌库/技能/武将事实中（引用缺失，§25）"
    m2 = re.search(r"(?:变身为|替换为|替换成)([^\s,，。;；]{2,6})", clause)
    if m2 and registry is not None:
        cand = m2.group(1)
        if cand not in registry.generals_by_name:
            return f"技能引用的武将 {cand!r} 不在武将事实中（data/武将统计/generals.json）"
    return None


def _ambiguous_verdict(clause: str, ctx: str | None = None) -> str | None:
    """歧义判定。``ctx`` 为整条技能正文（归一后）：代词与 X 的先行语以**全篇**为准，
    避免把「跨子句指代」误判为文本歧义（跨子句解析属 PARSER 覆盖缺口）。

    说明：
      * ``_AMBIG_UNCLOSED_PAREN``（子句在括号内被截断）**不**判文本歧义——这是 ``_split_clauses``
        切分器的缺陷（本子句不是完整语义单元），归入 PARSER_COVERAGE_GAP 更准确；命中时跳过
        后续 X / 代词判定，避免在残句上产生假阳性。
      * 不再复用 ``rules.KNOWN_OPEN_QUESTIONS``：那是 **2v2 规则层**未决问题，与技能文本歧义无关。
    """
    body = ctx if ctx else clause
    if _AMBIG_UNCLOSED_PAREN.search(clause):
        return None
    if _AMBIG_X_UNDEFINED.search(body) and not _AMBIG_X_DEFINED.search(body):
        return "出现未定义的动态变量 X（全篇未给出 X 的定义式），数量不可确定"
    if _AMBIG_PRONOUN.search(clause) and not _AMBIG_ANTECEDENT.search(body):
        return "出现代词「其/之」但全篇无先行语（缺少上下文），指代对象不可确定"
    return None


def _capability_verdict(clause: str) -> str | None:
    for rx, spec, reason in _CAPABILITY:
        if not rx.search(clause):
            continue
        if _schema_element_exists(spec):
            # 元素已存在（例如按 §29 扩展了 Schema）→ 降级，不再主张能力缺口
            return None
        return f"{reason}（所需元素 {spec} 在当前 Schema 中不存在）"
    return None


def _expressible_verdict(clause: str) -> str | None:
    for rx, kind, reason in _EXPRESSIBLE:
        if rx.search(clause):
            if kind in P.PRIMITIVE_KINDS or kind == "RuleModifier":
                return reason
            return None
    return None


def classify_clause(clause: str, registry: Registry | None = None,
                    raw_refs: Sequence[tuple[str, str]] | None = None,
                    ctx: str | None = None) -> ClauseVerdict:
    """子句级分类。判定顺序：引用 → 歧义 → 能力 → 可表达（默认）。

    ``raw_refs`` 为技能级原始方括号 token（含全角/半角区分）；为 None 时回退为扫描本子句。
    ``ctx`` 为技能级归一正文，用于代词 / X 的**跨子句**先行语判定；为 None 时仅看本子句。
    """
    ref = _reference_verdict(clause, registry, raw_refs)
    if ref is not None:
        return ClauseVerdict(clause, GAP_REFERENCE, ref)
    amb = _ambiguous_verdict(clause, ctx)
    if amb is not None:
        return ClauseVerdict(clause, GAP_AMBIGUOUS, amb)
    cap = _capability_verdict(clause)
    if cap is not None:
        return ClauseVerdict(clause, GAP_CAPABILITY, cap)
    exp = _expressible_verdict(clause)
    if exp is not None:
        return ClauseVerdict(clause, GAP_PARSER, f"可表达：{exp}；Parser 尚未提供该句式映射")
    return ClauseVerdict(
        clause, GAP_PARSER,
        "未识别子句语义；按保守方向归入 Parser 覆盖缺口（不主张能力缺口，§24.2 禁止猜测）")


def classify_skill(skill_id: str, text: str, *, name: str | None = None,
                   general: str | None = None, registry: Registry | None = None) -> GapRecord:
    """对单条技能正文做子句级分类，并给出技能级主归类。"""
    try:
        body_n = S.normalize_text(text)
    except Exception:
        body_n = text
    bare = body_n.rstrip(S._TRAILING_PUNCT).strip()
    try:
        body, _kind, _locked = S.strip_skill_prefixes(bare)
    except Exception:  # pragma: no cover - 文本层异常时保守回退
        body = bare
    clauses = _split_clauses(body) or [bare]
    # 引用核查以**原始文本**为准（保留全角【】/半角[] 区分），整条技能只在首个子句核查一次。
    raw_refs = _extract_raw_refs(text)
    verdicts = [classify_clause(c, registry, raw_refs if i == 0 else [], body)
                for i, c in enumerate(clauses)]
    cats = sorted({v.gap for v in verdicts}, key=lambda k: GAP_PRIORITY[k])
    primary = cats[0] if cats else GAP_PARSER
    return GapRecord(skill_id, name, general, text, primary, cats, verdicts)


def classify_all(registry: Registry | None = None) -> GapReport:
    """对 Registry 中全部技能跑 Pattern Parser，仅对 UNSUPPORTED 做缺口分类。"""
    reg = registry or Registry()
    rep = S.parse_all_skills(reg)
    by_id = {s["skill_id"]: s for s in reg.skills}

    report = GapReport(total=rep.total, parsed=len(rep.parsed),
                       unsupported=len(rep.unsupported), coverage=rep.coverage)
    for k in GAP_KINDS:
        report.by_kind[k] = []
    for u in rep.unsupported:
        sk = by_id.get(u.skill_id, {})
        rec = classify_skill(u.skill_id, sk.get("text", u.raw_text), name=sk.get("name"),
                            general=sk.get("source_general"), registry=reg)
        report.counts[rec.primary] += 1
        for c in rec.categories:
            report.clause_counts[c] += 1
        report.by_kind[rec.primary].append(rec)
    return report


def render_summary(report: GapReport) -> str:
    lines = [report.summary(), "", "技能级主归类："]
    for k in GAP_KINDS:
        lines.append(f"  {k:<20} {report.counts.get(k, 0):>4}   {GAP_LABELS[k]}")
    lines.append("")
    lines.append("子句级命中（一条技能可同时命中多类）：")
    for k, c in report.clause_counts.most_common():
        lines.append(f"  {k:<20} {c:>4}")
    return "\n".join(lines)


def main() -> int:
    report = classify_all()
    print(render_summary(report))
    out = ROOT / "data" / "skill_ir" / "gap_taxonomy.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
