# -*- coding: utf-8 -*-
"""§24 第五道门禁：Independent Verification（独立验证器）。

路线调整后的硬约束（用户要求 8）：
    Parser 与 Verifier **不得简单复用同一次生成结果**。
    验证器必须自己重新读原始技能文本，独立推导「该文本必须被 IR 覆盖的特征集」，
    再逐项核对 IR，而不是相信编译器输出的 evidence / parse_confidence。

因此本模块：
    * **不读取** CandidateIR.evidence 的任何结论（evidence 仅用于报告展示）；
    * 用独立词法扫描从 ``raw_text`` 重新推导 ``TextRequirements``；
    * 逐项做「文本要求 → IR 结构」的存在性 + **互斥性**核对，重点覆盖（用户要求 8）：
        条件是否全部进入 IR / 是否遗漏 Activation / 次数限制 / 目标限制 / 持续时间 /
        伤害 vs 失去体力 / 使用 vs 打出 / 实体牌 vs 虚拟牌 / 武将-技能动态变更 / X 动态变量；
    * 任一项硬性检查失败 → 该技能不得成为 Executable IR（门禁 FAIL）。

置信度（parse_confidence）**不参与**本模块判定，只作为报告附注（用户要求 4）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterator, Mapping, Sequence

from . import primitives as P
from . import skill_ir as S

# --------------------------------------------------------------- 文本特征扫描
_RE_CONDITION = re.compile(
    r"若|如果|除非|只要|当场上有|已受伤|没有手牌|没装备|未装备|手牌数(?:最少|最多)|"
    r"体力(?:值)?不(?:大|小)于|不小于|不大于")
_RE_OPTIONAL = re.compile(
    r"可以|(?<![不])可(?=将|视为|弃置|摸|获得|回复|交给|失去|造成|重铸|指定|使用|打出)")
_RE_COMPULSORY = re.compile(r"必须|须|强制")
_RE_LOCKED = re.compile(r"锁定技")
_RE_USAGE = re.compile(
    r"限一次|限[一二两三四五六七八九十\d]+次|每轮|每回合|每阶段|"
    r"第[一二两三四五六七八九十\d]+次|至多[一二两三四五六七八九十\d]+次")
_RE_TARGET = re.compile(
    r"[一二两三四五六七八九十\d]+名|至多|至少|你以外|任意名|所有角色|其他角色|目标角色")
_RE_DURATION = re.compile(r"直到|持续|永久|始终|本局|一直|回合结束前|本阶段内|此阶段内")
_RE_DAMAGE = re.compile(r"伤害")
_RE_HP_LOSS = re.compile(r"失去[一二两三四五六七八九十\d]*点?体力|失去体力")
_RE_USE = re.compile(r"使用")
_RE_PLAY = re.compile(r"打出")
_RE_VIRTUAL = re.compile(r"当【[^】]+】|当作【[^】]+】|视为使用|视为你?装备")
_RE_CHAR_MUT = re.compile(r"变身为|替换为|替换成|武将牌|改变性别|变更势力|变更武将|复活")
_RE_SKILL_MUT = re.compile(
    r"获得[一二两三四五六七八九十\d]*个?技能|失去[一二两三四五六七八九十\d]*个?技能|"
    r"视为拥有|废除技能|觉醒技")
_RE_XVAR = re.compile(r"[Xx]为|[Xx]张|为[Xx]|至多[为]?[Xx]")
_RE_CONTEST = re.compile(r"拼点")

# 能力守卫：这些机制在现有 §9 原语 / Schema 中确实无法表达（与 gap_taxonomy.CAPABILITY_CUES 一致）。
_CAPABILITY_GUARDS: tuple[tuple[str, str], ...] = (
    (r"拼点", "拼点：无 CONTEST 事件 / 无 Contest 原语"),
    (r"牌堆底", "牌堆底：无 DRAW_PILE_BOTTOM 区域取值"),
    (r"翻面|横置|连环状态", "翻面/横置/连环状态：PlayerState 无对应字段"),
    (r"伤害.{0,8}视为.{0,6}失去体力", "伤害视为失去体力：无 RuleModifier.rule=DAMAGE_TO_HP_LOSS"),
)
_CAPABILITY_GUARDS_C = tuple((re.compile(p), why) for p, why in _CAPABILITY_GUARDS)

_PHASE_WORDS = ("准备阶段", "判定阶段", "摸牌阶段", "出牌阶段", "弃牌阶段", "结束阶段")
_PHASE_EVENTS = ("PHASE_START", "PHASE_END")
_CLAUSE_SPLIT = re.compile(r"[。;,；]")
_PRESERVED = tuple(P.TRANSFORMATION_PRESERVED)


@dataclass(frozen=True)
class TextRequirements:
    """由原始技能文本**独立**推导出的「IR 必须覆盖的特征集」。"""

    raw_text: str
    clauses: tuple[str, ...]
    is_locked: bool
    has_condition: bool
    optional_cue: bool
    compulsory_cue: bool
    usage_cues: tuple[str, ...]
    target_cues: tuple[str, ...]
    duration_cues: tuple[str, ...]
    damage_cue: bool
    hp_loss_cue: bool
    use_cue: bool
    play_cue: bool
    virtual_cues: tuple[str, ...]
    char_mutation_cues: tuple[str, ...]
    skill_mutation_cues: tuple[str, ...]
    x_variable: bool
    contest_cue: bool

    def to_json(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["clauses"] = list(self.clauses)
        for k in ("usage_cues", "target_cues", "duration_cues", "virtual_cues",
                  "char_mutation_cues", "skill_mutation_cues"):
            d[k] = list(d[k])
        return d


def _all_matches(rx: re.Pattern[str], text: str) -> tuple[str, ...]:
    out: list[str] = []
    for m in rx.finditer(text):
        tok = m.group(0)
        if tok not in out:
            out.append(tok)
    return tuple(out)


def derive_requirements(raw_text: str, *, is_locked: bool | None = None) -> TextRequirements:
    """独立特征扫描。``is_locked`` 若为 None 则从原文自行判定（不看 IR）。"""
    try:
        text = S.normalize_text(raw_text)
    except Exception:
        text = raw_text
    clauses = tuple(c.strip() for c in _CLAUSE_SPLIT.split(text) if c.strip())
    locked = _RE_LOCKED.search(text) is not None if is_locked is None else is_locked
    return TextRequirements(
        raw_text=raw_text,
        clauses=clauses,
        is_locked=bool(locked),
        has_condition=_RE_CONDITION.search(text) is not None,
        optional_cue=_RE_OPTIONAL.search(text) is not None,
        compulsory_cue=_RE_COMPULSORY.search(text) is not None,
        usage_cues=_all_matches(_RE_USAGE, text),
        target_cues=_all_matches(_RE_TARGET, text),
        duration_cues=_all_matches(_RE_DURATION, text),
        damage_cue=_RE_DAMAGE.search(text) is not None,
        hp_loss_cue=_RE_HP_LOSS.search(text) is not None,
        use_cue=_RE_USE.search(text) is not None,
        play_cue=_RE_PLAY.search(text) is not None,
        virtual_cues=_all_matches(_RE_VIRTUAL, text),
        char_mutation_cues=_all_matches(_RE_CHAR_MUT, text),
        skill_mutation_cues=_all_matches(_RE_SKILL_MUT, text),
        x_variable=_RE_XVAR.search(text) is not None,
        contest_cue=_RE_CONTEST.search(text) is not None,
    )


# --------------------------------------------------------------- Condition 求值
def _resolve(path: str | None, facts: Mapping[str, Any]) -> Any:
    if not path:
        return None
    node: Any = facts
    for part in path.split("."):
        if isinstance(node, Mapping) and part in node:
            node = node[part]
        else:
            return None
    return node


def eval_condition(cond: Mapping[str, Any] | None, facts: Mapping[str, Any]) -> bool:
    """确定性求值 Condition DSL（§24.2 AUTO_TEST 门禁使用；未知算子一律返回 False）。"""
    if not cond:
        return True
    op = cond.get("op")
    if op == "ALWAYS":
        return True
    if op == "NEVER":
        return False
    operands = cond.get("operands") or []
    if op == "AND":
        return all(eval_condition(o, facts) for o in operands)
    if op == "OR":
        return any(eval_condition(o, facts) for o in operands)
    if op == "NOT":
        return not eval_condition(operands[0], facts) if operands else False
    left = _resolve(cond.get("path"), facts)
    right = cond.get("value")
    try:
        if op == "EQ":
            return left == right
        if op == "NEQ":
            return left != right
        if op == "GT":
            return left is not None and left > right
        if op == "GTE":
            return left is not None and left >= right
        if op == "LT":
            return left is not None and left < right
        if op == "LTE":
            return left is not None and left <= right
        if op == "IN":
            return left in (right or [])
        if op == "CONTAINS":
            return left is not None and right in left
        if op == "EXISTS":
            return left is not None
    except TypeError:
        return False
    return False


# ------------------------------------------------------------------- IR 遍历
def iter_primitives(ir: Mapping[str, Any]) -> Iterator[tuple[Mapping[str, Any], str, Mapping[str, Any]]]:
    for tr in ir.get("triggers", []) or []:
        for bucket in ("cost", "effects"):
            for prim in tr.get(bucket, []) or []:
                yield tr, bucket, prim


def _primitives(ir: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [p for _, _, p in iter_primitives(ir)]


def _rule_name(prim: Mapping[str, Any]) -> str | None:
    if prim.get("kind") != "RuleModifier":
        return None
    return ((prim.get("value") or {}).get("rule_modifier") or {}).get("rule")


def _rule_target(prim: Mapping[str, Any]) -> Any:
    if prim.get("kind") != "RuleModifier":
        return None
    return ((prim.get("value") or {}).get("rule_modifier") or {}).get("target")


def _prim_target(prim: Mapping[str, Any]) -> Any:
    v = prim.get("value") or {}
    return v.get("target") or v.get("target_player") or v.get("player") or v.get("to_player")


def _op_of(cond: Mapping[str, Any] | None) -> str | None:
    return (cond or {}).get("op")


# ---------------------------------------------------------------- 检查结果结构
@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    problems: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"check": self.name, "passed": self.passed, "detail": self.detail,
                "problems": list(self.problems)}


@dataclass
class VerifyReport:
    skill_id: str
    checks: list[CheckResult] = field(default_factory=list)
    requirements: TextRequirements | None = None

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def problems(self) -> list[str]:
        out: list[str] = []
        for c in self.checks:
            out.extend(f"[{c.name}] {p}" for p in c.problems)
        return out

    @property
    def failed_checks(self) -> list[str]:
        return [c.name for c in self.checks if not c.passed]

    def render(self) -> str:
        head = "PASS" if self.passed else "FAIL"
        lines = [f"[VERIFY {head}] {self.skill_id}｜检查 {len(self.checks)} 项｜"
                 f"失败 {len(self.failed_checks)} 项"]
        for c in self.checks:
            mark = "ok" if c.passed else "!!"
            lines.append(f"  {mark} {c.name}：{c.detail}")
            for p in c.problems:
                lines.append(f"     - {p}")
        return "\n".join(lines)

    def to_json(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "passed": self.passed,
            "failed_checks": self.failed_checks,
            "checks": [c.to_json() for c in self.checks],
            "requirements": self.requirements.to_json() if self.requirements else None,
        }


# ------------------------------------------------------------------ 主验证入口
def verify_ir(ir: Mapping[str, Any] | None, raw_text: str, *,
              unparsed_clauses: Sequence[str] = (), ) -> VerifyReport:
    """独立验证：用文本要求核对 IR。不读取任何编译器 evidence / 置信度。"""
    sid = str((ir or {}).get("skill_id") or "(unknown)")
    rep = VerifyReport(skill_id=sid)
    req = derive_requirements(raw_text)
    rep.requirements = req

    def add(name: str, passed: bool, detail: str, problems: Sequence[str] = ()) -> None:
        rep.checks.append(CheckResult(name, passed, detail, list(problems)))

    # 0) IR 结构可用性
    if ir is None:
        add("ir_present", False, "无 Candidate IR", ["IR 为空，无法验证"])
        return rep
    triggers = list(ir.get("triggers", []) or [])
    prims = _primitives(ir)
    add("ir_present", True, f"triggers={len(triggers)}｜primitives={len(prims)}")

    # 1) 原文必须完整进入 IR：编译器不得丢弃任何子句
    add("no_orphan_clause", not unparsed_clauses,
        f"未映射子句 {len(list(unparsed_clauses))} 条",
        [f"子句未进入 IR：{c!r}" for c in unparsed_clauses])

    # 2) 条件是否全部进入 IR
    if req.has_condition:
        ops = [_op_of(tr.get("condition")) for tr in triggers]
        substantive = [o for o in ops if o not in (None, "ALWAYS")]
        add("condition_coverage", bool(substantive),
            f"文本含条件线索；IR 条件算子={ops}",
            [] if substantive else ["原技能文本含条件（若/如果/只要…），IR 中却没有非 ALWAYS 条件"])
    else:
        add("condition_coverage", True, "文本无条件线索，跳过")

    # 3) Activation 完整性（可以 / 必须 / 锁定技）
    activation = ir.get("activation")
    act_problems: list[str] = []
    if req.is_locked and activation not in ("LOCKED", "COMPULSORY"):
        act_problems.append(f"文本为锁定技，activation 应为 LOCKED/COMPULSORY，实际 {activation!r}")
    if req.compulsory_cue and activation not in ("COMPULSORY", "LOCKED"):
        act_problems.append(f"文本含『必须/强制』，activation 应为 COMPULSORY/LOCKED，实际 {activation!r}")
    if (not req.is_locked) and req.optional_cue and activation != "OPTIONAL":
        act_problems.append(f"文本含『可以』，activation 应为 OPTIONAL，实际 {activation!r}")
    add("activation_completeness", not act_problems,
        f"activation={activation}｜锁定={req.is_locked}｜可={req.optional_cue}｜强制={req.compulsory_cue}",
        act_problems)

    # 4) 次数限制
    if req.usage_cues:
        ok = any(tr.get("usage_limit") for tr in triggers) or any(
            _rule_name(p) in ("USAGE_COUNT_MODIFY", "SKILL_USAGE_LIMIT") for p in prims)
        add("usage_limit_coverage", ok,
            f"文本次数线索={list(req.usage_cues)}",
            [] if ok else ["文本含次数限制，IR 既无 usage_limit 也无次数类 RuleModifier"])
    else:
        add("usage_limit_coverage", True, "文本无次数线索，跳过")

    # 5) 目标限制
    if req.target_cues:
        ok = any(tr.get("target_constraint") for tr in triggers) or any(
            (_prim_target(p) is not None) or (_rule_target(p) is not None) for p in prims)
        add("target_limit_coverage", ok,
            f"文本目标线索={list(req.target_cues)}",
            [] if ok else ["文本含目标限制，IR 中无 target_constraint / 目标字段"])
    else:
        add("target_limit_coverage", True, "文本无目标线索，跳过")

    # 6) 持续时间
    if req.duration_cues:
        ok = any(tr.get("duration") for tr in triggers) or any(
            p.get("kind") == "PersistentEffect" for p in prims)
        add("duration_coverage", ok, f"文本持续线索={list(req.duration_cues)}",
            [] if ok else ["文本含持续时间线索，IR 中无 duration / PersistentEffect"])
    else:
        add("duration_coverage", True, "文本无持续线索，跳过")

    # 7) 触发时机：以阶段词开头的技能必须挂阶段事件
    first = req.clauses[0] if req.clauses else ""
    if any(first.startswith(w) for w in _PHASE_WORDS):
        evs = [tr.get("on_event") for tr in triggers]
        ok = any(e in _PHASE_EVENTS for e in evs) and all(e != "GAME_START" for e in evs)
        add("timing_clause_coverage", ok, f"首子句={first!r}｜on_event={evs}",
            [] if ok else ["首子句为阶段词，IR 却未挂 PHASE_START/PHASE_END（或误挂 GAME_START）"])
    elif first.startswith(("当", "每当")):
        evs = [tr.get("on_event") for tr in triggers]
        ok = all(e != "GAME_START" for e in evs)
        add("timing_clause_coverage", ok, f"首子句={first!r}｜on_event={evs}",
            [] if ok else ["首子句为『当…』触发式，IR 却挂到 GAME_START"])
    else:
        add("timing_clause_coverage", True, f"首子句={first!r}，非阶段/触发式，跳过")

    # 8) 伤害 vs 失去体力（不得合并）
    hp_prims = [p for p in prims
                if p.get("kind") == "ResourceMutation"
                and (p.get("value") or {}).get("resource") == "HP"]
    causes = [(p.get("value") or {}).get("cause") for p in hp_prims]
    dmg_problems: list[str] = []
    if req.damage_cue and not req.hp_loss_cue and "HP_LOSS" in causes:
        dmg_problems.append("文本只提『伤害』，IR 却出现 HP_LOSS —— 伤害与失去体力被错误合并")
    if req.hp_loss_cue and not req.damage_cue and "DAMAGE" in causes:
        dmg_problems.append("文本只提『失去体力』，IR 却出现 DAMAGE —— 被错误合并")
    for p in hp_prims:
        if (p.get("value") or {}).get("cause") is None:
            dmg_problems.append(f"HP 变动缺少 cause（DAMAGE/HP_LOSS/HP_RECOVER 不得省略）：{p.get('value')}")
    add("damage_vs_hp_loss", not dmg_problems,
        f"伤害线索={req.damage_cue}｜失去体力线索={req.hp_loss_cue}｜IR causes={causes}",
        dmg_problems)

    # 9) 使用 vs 打出（不得合并）
    trans = [p for p in prims if p.get("kind") == "Transformation"]
    up_problems: list[str] = []
    if trans:
        usages = {(p.get("value") or {}).get("usage") for p in trans}
        joined = " ".join(u or "" for u in usages)
        if req.use_cue and req.play_cue and "EITHER_USE_OR_PLAY" not in usages:
            up_problems.append(f"文本同时含『使用』与『打出』，Transformation.usage 应为 EITHER_USE_OR_PLAY，实际 {usages}")
        if req.use_cue and not req.play_cue and "USE" not in joined:
            up_problems.append(f"文本只含『使用』，Transformation.usage 应含 USE，实际 {usages}")
        if req.play_cue and not req.use_cue and "PLAY" not in joined:
            up_problems.append(f"文本只含『打出』，Transformation.usage 应含 PLAY，实际 {usages}")
    add("use_vs_play", not up_problems,
        f"使用={req.use_cue}｜打出={req.play_cue}｜transformation={len(trans)}", up_problems)

    # 10) 实体牌 vs 虚拟牌（Transformation 六项保留；不得凭空捏造）
    pv_problems: list[str] = []
    if req.virtual_cues:
        if not trans:
            pv_problems.append(f"文本含虚拟牌线索，IR 却没有 Transformation：{list(req.virtual_cues)}")
        for p in trans:
            v = p.get("value") or {}
            preserve = set(v.get("preserve") or [])
            missing = [k for k in _PRESERVED if k not in preserve]
            if missing:
                pv_problems.append(f"Transformation 未保留 §9.9 六项中的 {missing}（实体牌信息会丢失）")
            virt = v.get("virtual_card") or v.get("virtual") or {}
            if not virt.get("virtual_name"):
                pv_problems.append("Transformation 缺少 virtual_card.virtual_name（虚拟牌未标识）")
            if not (v.get("physical_card") or v.get("physical_filter") or v.get("ir_relative")):
                pv_problems.append("Transformation 缺少实体牌侧信息（physical_card/physical_filter/ir_relative）")
    else:
        if trans:
            pv_problems.append(f"文本无虚拟牌线索（视为/当作【牌】），IR 却凭空出现 {len(trans)} 个 Transformation")
    add("physical_vs_virtual", not pv_problems,
        f"虚拟线索={list(req.virtual_cues)}｜transformation={len(trans)}", pv_problems)

    # 11) 武将/技能动态变更（不得捏造、不得遗漏）
    cm_prims = [p for p in prims if p.get("kind") == "CharacterMutation"]
    sm_prims = [p for p in prims if p.get("kind") == "SkillMutation"]
    cm_problems: list[str] = []
    if req.char_mutation_cues and not cm_prims:
        cm_problems.append(f"文本含武将变更线索，IR 却无 CharacterMutation：{list(req.char_mutation_cues)}")
    if not req.char_mutation_cues and cm_prims:
        cm_problems.append("文本无武将变更线索，IR 却凭空出现 CharacterMutation")
    if req.skill_mutation_cues and not sm_prims:
        cm_problems.append(f"文本含技能增减线索，IR 却无 SkillMutation：{list(req.skill_mutation_cues)}")
    if not req.skill_mutation_cues and sm_prims:
        cm_problems.append("文本无技能增减线索，IR 却凭空出现 SkillMutation")
    add("character_mutation_fidelity", not cm_problems,
        f"武将线索={list(req.char_mutation_cues)}｜技能线索={list(req.skill_mutation_cues)}",
        cm_problems)

    # 12) X 等动态变量必须落到 amount_expr / quantity（不得硬编码猜测）
    if req.x_variable:
        found = False
        for p in prims:
            v = p.get("value") or {}
            for key in ("amount_expr", "quantity", "value", "count_expr"):
                val = v.get(key)
                if isinstance(val, str) and ("X" in val or "x" in val):
                    found = True
            obj = v.get("rule_modifier")
            if isinstance(obj, Mapping):
                val = obj.get("value")
                if isinstance(val, str) and ("X" in val or "x" in val):
                    found = True
        add("x_variable_coverage", found, "文本含 X 动态变量",
            [] if found else ["文本含 X 动态变量，IR 中无含 X 的 amount_expr/quantity/value"])
    else:
        add("x_variable_coverage", True, "文本无 X 动态变量，跳过")

    # 13) 能力守卫：现有 IR 无法表达的机制不得被「凑」出来
    guard_problems: list[str] = []
    for rx, why in _CAPABILITY_GUARDS_C:
        if rx.search(req.raw_text):
            guard_problems.append(f"命中能力缺口（IR 无法表达，必须 Unsupported）：{why}")
    add("capability_guard", not guard_problems, "能力守卫核对", guard_problems)

    return rep


def render_summary(rep: VerifyReport) -> str:
    return rep.render()
