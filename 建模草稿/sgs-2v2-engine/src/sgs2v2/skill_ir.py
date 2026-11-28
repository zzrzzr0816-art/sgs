# -*- coding: utf-8 -*-
"""§8 / §24 Skill IR：技能原文 → 结构化 IR 的解析、校验与自动测试生成。

开发文档铁律（§24）：
    禁止  LLM → 直接输出 IR → 直接执行
    必须  技能文本 → Parser → Schema Validation → Rule Consistency Check
                     → 自动测试 → Executable IR

因此本模块只负责「表达」与「校验」，**不执行**任何技能效果。任何无法映射到
§9 十二类原语的片段，必须按 §24.2 停止并输出 Unsupported Rule
（原始技能文本 / 无法映射部分 / 当前缺失原语 / 建议扩展 / 影响范围），
**禁止静默猜测、禁止填默认值继续跑**（§25 / §30）。

若干约定（本模块显式声明，避免隐式假设）：
    * 「持续性规则修正」（距离 / 攻击范围 / 手牌上限 / 使用次数 / 不能被指定为
      目标 等）没有触发事件，按 §8 的强制结构挂到 ``GAME_START`` 上，
      ``duration`` 取 ``PERMANENT``，``activation`` 取 ``INHERENT``。这是约定。
    * 「主动技」在 IR 中以 ``PHASE_START`` + ``condition: event.phase == PLAY``
      表达，``timing`` 取 ``DURING``。
    * 文本前置的「锁定技 / 觉醒技 / 限定技 / 使命技」会剥离为 ``skill_kind``，
      正文按剩余部分匹配；``raw_text`` 始终保留原文，剥离可回溯。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, NoReturn, Sequence

from . import primitives as P
from .registry import Registry

# --------------------------------------------------------------------- schema
ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "schemas" / "sgs-core.schema.json"


def _load_schema() -> dict[str, Any]:
    if not SCHEMA_PATH.exists():
        raise RuntimeError(
            f"缺少 Schema 文件 {SCHEMA_PATH}；§25 规定规范/版本缺失必须停止，不得继续（§24/§25）"
        )
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


SCHEMA: dict[str, Any] = _load_schema()
DEFS: Mapping[str, Any] = SCHEMA["$defs"]


def _ptr(root: Mapping[str, Any], path: str) -> Any:
    node: Any = root
    for part in path.split("/"):
        node = node[part]
    return node


def _enum_def(def_name: str) -> tuple[str, ...]:
    return tuple(DEFS[def_name]["enum"])


# 受控枚举全部从 Schema 读取，保证「新增取值必须同步改 Schema（§25）」不被绕过。
PLAYER_IDS: tuple[str, ...] = ("player_A", "player_B", "player_C", "player_D")
PLAYER_ID_PATTERN: str = DEFS["PlayerId"]["pattern"]
SKILL_ID_PATTERN: str = DEFS["SkillId"]["pattern"]
RELATIONS: tuple[str, ...] = _enum_def("Relation")
SUITS: tuple[str, ...] = _enum_def("Suit")
PHASE_VALUES: tuple[str, ...] = _enum_def("Phase")
CARD_TYPES: tuple[str, ...] = _enum_def("CardType")
DURATION_VALUES: tuple[str, ...] = _enum_def("Duration")
EVENT_TYPES: tuple[str, ...] = tuple(_ptr(DEFS["Event"], "properties/type/enum"))
RULE_NAMES: tuple[str, ...] = tuple(_ptr(DEFS["RuleModifier"], "properties/rule/enum"))
RULE_OPERATIONS: tuple[str, ...] = tuple(_ptr(DEFS["RuleModifier"], "properties/operation/enum"))
RULE_SOURCE_KINDS: tuple[str, ...] = tuple(
    _ptr(DEFS["RuleModifier"], "properties/source/properties/kind/enum"))
SKILL_KINDS: tuple[str, ...] = tuple(_ptr(DEFS["SkillIR"], "properties/skill_kind/enum"))
ACTIVATIONS: tuple[str, ...] = tuple(_ptr(DEFS["SkillIR"], "properties/activation/enum"))
TIMINGS: tuple[str, ...] = tuple(
    _ptr(DEFS["SkillIR"], "properties/triggers/items/properties/timing/enum"))
USAGE_SCOPES: tuple[str, ...] = tuple(_ptr(DEFS["UsageLimit"], "properties/scope/enum"))
CONDITION_OPS: tuple[str, ...] = tuple(_ptr(DEFS["Condition"], "properties/op/enum"))

IR_VERSION = "1.0"
SELF = "SELF"
TARGET = "TARGET"
OTHER = "OTHER"

# 待官方文本核定的开放问题：不参与自动推断，命中时按 §24.2 走 Unsupported。
KNOWN_OPEN_QUESTIONS: tuple[str, ...] = (
    "铁索连环重铸/结算是否包含使用者自身",
    "2v2 中队友之间是否豁免距离限制",
    "借刀杀人中 A 所指名的角色是否可以为使用者本人",
)

try:  # Schema 校验是 §24 的强制环节；缺失时 validate_ir 会显式报错而非静默跳过。
    from jsonschema import Draft202012Validator as _Draft202012Validator
    HAS_JSONSCHEMA = True
except Exception:  # pragma: no cover - 环境已装 jsonschema，此处仅兜底
    _Draft202012Validator = None  # type: ignore[assignment]
    HAS_JSONSCHEMA = False


def _build_ir_validator() -> Any:
    """把 $defs/SkillIR 内联进以 $defs 为根的文档，使 ``#/$defs/...`` 形式的
    $ref 能在同一份文档内解析，避免依赖 referencing registry。"""
    if not HAS_JSONSCHEMA:
        return None
    root: dict[str, Any] = {
        "$schema": SCHEMA.get("$schema", "https://json-schema.org/draft/2020-12/schema"),
        "$id": "https://sgs2v2.local/schemas/sgs-core.schema.json#ircheck",
        "$defs": DEFS,
    }
    root.update(dict(DEFS["SkillIR"]))
    return _Draft202012Validator(root)


SKILL_IR_VALIDATOR = _build_ir_validator()


# --------------------------------------------------------------- §25 错误输出
@dataclass(frozen=True)
class ErrorReport:
    """§25 固定 ERROR 输出（1 行头 + 10 个字段）。"""

    location: str
    given_input: str
    expected: str
    actual: str
    cause: str
    impact: str
    fix: str
    need_schema: str = "否"
    need_ir: str = "否"
    need_doc: str = "否"

    def render(self) -> str:
        return "\n".join([
            "ERROR",
            f"发生位置：{self.location}",
            f"输入：{self.given_input}",
            f"预期：{self.expected}",
            f"实际：{self.actual}",
            f"可能原因：{self.cause}",
            f"影响范围：{self.impact}",
            f"建议修复：{self.fix}",
            f"是否需要修改 Schema：{self.need_schema}",
            f"是否需要修改 IR：{self.need_ir}",
            f"是否需要修改开发文档：{self.need_doc}",
        ])

    def to_json(self) -> dict[str, Any]:
        return {
            "location": self.location, "given_input": self.given_input,
            "expected": self.expected, "actual": self.actual, "cause": self.cause,
            "impact": self.impact, "fix": self.fix, "need_schema": self.need_schema,
            "need_ir": self.need_ir, "need_doc": self.need_doc,
        }


class SkillIRError(RuntimeError):
    """Skill IR 构造/校验失败（§25『必须停止』）。"""

    def __init__(self, message: str, *, report: ErrorReport | None = None) -> None:
        super().__init__(message)
        self.report = report


def _fail(location: str, given: str, expected: str, actual: str, cause: str,
          impact: str, fix: str, *, need_schema: str = "否", need_ir: str = "否",
          need_doc: str = "否") -> NoReturn:
    report = ErrorReport(location, given, expected, actual, cause, impact, fix,
                         need_schema, need_ir, need_doc)
    raise SkillIRError(report.render(), report=report)


# ------------------------------------------------------------- §24.2 无法解析
@dataclass(frozen=True)
class UnsupportedFragment:
    fragment: str
    missing_primitive: str
    suggested_extension: str | None = None

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"fragment": self.fragment, "missing_primitive": self.missing_primitive}
        if self.suggested_extension:
            d["suggested_extension"] = self.suggested_extension
        return d


@dataclass
class UnsupportedRule:
    """§24.2 无法解析时必须输出的完整报告。"""

    skill_id: str
    raw_text: str
    fragments: list[UnsupportedFragment] = field(default_factory=list)
    impact: str = "该技能不可进入 Executable IR；相关决策点不得进入训练集"
    reason: str = ""

    @property
    def missing_primitives(self) -> list[str]:
        seen: list[str] = []
        for f in self.fragments:
            if f.missing_primitive not in seen:
                seen.append(f.missing_primitive)
        return seen

    @property
    def suggested_extensions(self) -> list[str]:
        return [f.suggested_extension for f in self.fragments if f.suggested_extension]

    def render(self) -> str:
        lines = [
            "Unsupported Rule",
            f"技能ID：{self.skill_id}",
            f"原始技能文本：{self.raw_text}",
            "无法映射部分：",
        ]
        if self.fragments:
            lines += [f"  - {f.fragment}  →  缺失原语：{f.missing_primitive}" for f in self.fragments]
        else:
            lines.append("  - （整条技能未命中任何已注册解析模式）")
        lines.append(f"当前缺失原语：{self.missing_primitives or ['（无，属模式库未覆盖）']}")
        lines.append(f"建议扩展：{self.suggested_extensions or ['按 §9 原语拆分后新增解析模式']}")
        lines.append(f"影响范围：{self.impact}")
        if self.reason:
            lines.append(f"停止原因：{self.reason}")
        return "\n".join(lines)

    def to_json(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id, "raw_text": self.raw_text,
            "fragments": [f.to_json() for f in self.fragments],
            "missing_primitives": self.missing_primitives,
            "suggested_extensions": self.suggested_extensions,
            "impact": self.impact, "reason": self.reason,
        }


# --------------------------------------------------------------- Condition DSL
def condition(op: str, *, path: str | None = None, value: Any = None,
              operands: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    if op not in CONDITION_OPS:
        _fail("skill_ir.condition", f"op={op!r}", f"op ∈ {CONDITION_OPS}", f"{op!r}",
              "算子不在受控枚举内", "IR 无法通过 Schema 校验",
              "改用受控算子，或按 §25 扩展 Schema 后再使用", need_schema="是")
    c: dict[str, Any] = {"op": op}
    if path is not None:
        c["path"] = path
    if value is not None or op in ("EQ", "NEQ", "GT", "GTE", "LT", "LTE", "IN", "CONTAINS"):
        c["value"] = value
    if operands:
        c["operands"] = list(operands)
    return c


def EQ(path: str, value: Any) -> dict[str, Any]:
    return condition("EQ", path=path, value=value)


def NEQ(path: str, value: Any) -> dict[str, Any]:
    return condition("NEQ", path=path, value=value)


def GT(path: str, value: Any) -> dict[str, Any]:
    return condition("GT", path=path, value=value)


def GTE(path: str, value: Any) -> dict[str, Any]:
    return condition("GTE", path=path, value=value)


def LT(path: str, value: Any) -> dict[str, Any]:
    return condition("LT", path=path, value=value)


def LTE(path: str, value: Any) -> dict[str, Any]:
    return condition("LTE", path=path, value=value)


def IN(path: str, values: Sequence[Any]) -> dict[str, Any]:
    return condition("IN", path=path, value=list(values))


def EXISTS(path: str) -> dict[str, Any]:
    return condition("EXISTS", path=path)


def ALWAYS() -> dict[str, Any]:
    return condition("ALWAYS")


def NEVER() -> dict[str, Any]:
    return condition("NEVER")


def AND(*conds: Mapping[str, Any]) -> dict[str, Any]:
    flat = [c for c in conds if c]
    if not flat:
        return ALWAYS()
    if len(flat) == 1:
        return dict(flat[0])
    return condition("AND", operands=flat)


def OR(*conds: Mapping[str, Any]) -> dict[str, Any]:
    flat = [c for c in conds if c]
    if not flat:
        return NEVER()
    if len(flat) == 1:
        return dict(flat[0])
    return condition("OR", operands=flat)


def phase_is(phase: str) -> dict[str, Any]:
    if phase not in PHASE_VALUES:
        _fail("skill_ir.phase_is", f"phase={phase!r}", f"phase ∈ {PHASE_VALUES}", f"{phase!r}",
              "阶段取值非法", "条件恒不成立", "修正阶段取值")
    return EQ("event.phase", phase)


def actor_is_self() -> dict[str, Any]:
    return EQ("event.actor", SELF)


# -------------------------------------------------------------------- IR 构件
def usage_limit(scope: str, count: int | None = None, *, per_target: bool = False) -> dict[str, Any]:
    if scope not in USAGE_SCOPES:
        _fail("skill_ir.usage_limit", f"scope={scope!r}", f"scope ∈ {USAGE_SCOPES}", f"{scope!r}",
              "次数作用域非法", "IR 无法通过 Schema 校验", "改用受控作用域")
    if count is not None and (not isinstance(count, int) or isinstance(count, bool)):
        _fail("skill_ir.usage_limit", f"count={count!r}", "count 为整数或 null", f"{count!r}",
              "次数必须是整数", "IR 无法通过 Schema 校验", "改为整数次数")
    return {"scope": scope, "count": count, "per_target": bool(per_target)}


_TARGET_CONSTRAINT_KEYS = (
    "min_targets", "max_targets", "relation", "include_self", "distance_max",
    "requires_hand_cards", "requires_equipment", "gender_diff",
)


def target_constraint(*, allowed: Mapping[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """目标约束。可用 ``allowed={...}`` 或直接关键字传入受控字段。"""
    data: dict[str, Any] = {}
    if allowed:
        data.update(allowed)
    data.update(kwargs)
    unknown = [k for k in data if k not in _TARGET_CONSTRAINT_KEYS]
    if unknown:
        _fail("skill_ir.target_constraint", f"未知字段 {unknown}",
              f"字段 ⊆ {_TARGET_CONSTRAINT_KEYS}", f"{unknown}",
              "出现 Schema 未定义的字段", "IR 无法通过 Schema 校验",
              "改用受控字段，或按 §25 扩展 Schema", need_schema="是")
    if data.get("relation") is not None:
        bad = [r for r in data["relation"] if r not in RELATIONS]
        if bad:
            _fail("skill_ir.target_constraint", f"relation={data['relation']!r}",
                  f"relation ⊆ {RELATIONS}", f"非法关系 {bad}",
                  "关系必须从当前决策者视角计算（§4.3）", "IR 无法通过 Schema 校验",
                  "改用 SELF/ALLY/ENEMY/ENEMY_A/ENEMY_B")
    return data


def trigger(
    on_event: str,
    *,
    condition: Mapping[str, Any] | None = None,
    effects: Sequence[Mapping[str, Any]] | None = None,
    cost: Sequence[Mapping[str, Any]] | None = None,
    timing: str = "AFTER",
    usage_limit: Mapping[str, Any] | None = None,
    duration: str | None = None,
    target_constraint: Mapping[str, Any] | None = None,
    priority: int | None = None,
) -> dict[str, Any]:
    """构造 SkillIR.triggers 的一项。字段严格受限于 Schema 内联 Trigger。"""
    if on_event not in EVENT_TYPES:
        _fail("skill_ir.trigger", f"on_event={on_event!r}",
              f"on_event ∈ Event.type（共 {len(EVENT_TYPES)} 值）", f"{on_event!r}",
              "引用的事件类型不在受控枚举内", "IR 无法通过 Schema 校验",
              "改用受控事件，或按 §25 扩展 Event.type 枚举", need_schema="是")
    if timing not in TIMINGS:
        _fail("skill_ir.trigger", f"timing={timing!r}", f"timing ∈ {TIMINGS}", f"{timing!r}",
              "时机取值非法", "IR 无法通过 Schema 校验", "改用受控时机")
    if duration is not None and duration not in DURATION_VALUES:
        _fail("skill_ir.trigger", f"duration={duration!r}", f"duration ∈ {DURATION_VALUES}",
              f"{duration!r}", "生命周期非法", "IR 无法通过 Schema 校验",
              "显式给出生命周期（§9.11）")
    effs = list(effects or [])
    if not effs:
        _fail("skill_ir.trigger", f"on_event={on_event!r}", "effects 至少 1 个", "effects 为空",
              "§8 要求触发必须产生效果", "IR 无法通过 Schema 校验",
              "补齐 effects；若确无效果则该技能应走 Unsupported（§24.2）")
    t: dict[str, Any] = {
        "on_event": on_event,
        "timing": timing,
        "condition": dict(condition) if condition is not None else ALWAYS(),
        "effects": effs,
    }
    if cost:
        t["cost"] = list(cost)
    if usage_limit is not None:
        t["usage_limit"] = dict(usage_limit)
    if duration is not None:
        t["duration"] = duration
    if target_constraint is not None:
        t["target_constraint"] = dict(target_constraint)
    if priority is not None:
        t["priority"] = priority
    return t


def skill_ir(
    skill_id: str,
    activation: str,
    triggers: Sequence[Mapping[str, Any]],
    *,
    skill_kind: str | None = None,
    skill_name: str | None = None,
    raw_text: str | None = None,
    parse_confidence: str = "EXACT",
    unsupported_fragments: Sequence[UnsupportedFragment] | None = None,
    ir_version: str = IR_VERSION,
) -> dict[str, Any]:
    if not re.fullmatch(SKILL_ID_PATTERN, skill_id):
        _fail("skill_ir.skill_ir", f"skill_id={skill_id!r}", f"skill_id 匹配 {SKILL_ID_PATTERN}",
              f"{skill_id!r}", "技能 ID 形态非法", "IR 无法通过 Schema 校验",
              "使用『武将ID:技能中文名』形态")
    if activation not in ACTIVATIONS:
        _fail("skill_ir.skill_ir", f"activation={activation!r}", f"activation ∈ {ACTIVATIONS}",
              f"{activation!r}", "发动方式非法", "IR 无法通过 Schema 校验", "改用受控发动方式")
    if skill_kind is not None and skill_kind not in SKILL_KINDS:
        _fail("skill_ir.skill_ir", f"skill_kind={skill_kind!r}", f"skill_kind ∈ {SKILL_KINDS}",
              f"{skill_kind!r}", "技能类别非法", "IR 无法通过 Schema 校验", "改用受控技能类别")
    if not triggers:
        _fail("skill_ir.skill_ir", f"skill_id={skill_id!r}", "triggers 至少 1 项", "triggers 为空",
              "§8 要求 SkillIR.triggers minItems=1", "IR 无法通过 Schema 校验", "补齐 triggers")
    if parse_confidence not in ("EXACT", "PARTIAL", "UNSUPPORTED"):
        _fail("skill_ir.skill_ir", f"parse_confidence={parse_confidence!r}",
              "parse_confidence ∈ (EXACT, PARTIAL, UNSUPPORTED)", f"{parse_confidence!r}",
              "置信度取值非法", "IR 无法通过 Schema 校验", "改用受控置信度")

    ir: dict[str, Any] = {
        "ir_version": ir_version,
        "skill_id": skill_id,
        "activation": activation,
        "triggers": [dict(t) for t in triggers],
    }
    if skill_name is not None:
        ir["skill_name"] = skill_name
    if skill_kind is not None:
        ir["skill_kind"] = skill_kind
    if raw_text is not None:
        ir["raw_text"] = raw_text
    ir["parse_confidence"] = parse_confidence
    if unsupported_fragments:
        ir["unsupported_fragments"] = [f.to_json() for f in unsupported_fragments]
    return ir


# --------------------------------------------------- RuleModifier 与效果包装
def rule_modifier_obj(
    rule: str,
    operation: str,
    *,
    source_kind: str = "SKILL",
    source_id: str | None = None,
    owner: str | None = None,
    target: str | None = None,
    value: Any = None,
    duration: str | None = None,
) -> dict[str, Any]:
    """§9.8 RuleModifier（注意：这是 $defs/RuleModifier，不是 Primitive）。"""
    if rule not in RULE_NAMES:
        _fail("skill_ir.rule_modifier_obj", f"rule={rule!r}", f"rule ∈ 受控规则名（共 {len(RULE_NAMES)}）",
              f"{rule!r}", "规则名不在受控表内", "IR 无法通过 Schema 校验",
              "改用受控规则名，或按 §25 扩展 Schema（§29 允许先修 Schema）", need_schema="是")
    if operation not in RULE_OPERATIONS:
        _fail("skill_ir.rule_modifier_obj", f"operation={operation!r}",
              f"operation ∈ {RULE_OPERATIONS}", f"{operation!r}", "操作不在受控表内",
              "IR 无法通过 Schema 校验", "改用受控操作")
    if source_kind not in RULE_SOURCE_KINDS:
        _fail("skill_ir.rule_modifier_obj", f"source.kind={source_kind!r}",
              f"source.kind ∈ {RULE_SOURCE_KINDS}", f"{source_kind!r}", "来源类型非法",
              "IR 无法通过 Schema 校验", "改用受控来源类型")
    if duration is not None and duration not in DURATION_VALUES:
        _fail("skill_ir.rule_modifier_obj", f"duration={duration!r}",
              f"duration ∈ {DURATION_VALUES}", f"{duration!r}", "生命周期非法",
              "IR 无法通过 Schema 校验", "显式给出生命周期")
    if owner is not None and not re.fullmatch(PLAYER_ID_PATTERN, owner):
        _fail("skill_ir.rule_modifier_obj", f"owner={owner!r}", f"owner 匹配 {PLAYER_ID_PATTERN} 或 null",
              f"{owner!r}", "owner 必须是 Player ID（§4.1）", "IR 无法通过 Schema 校验",
              "改用 player_A..player_D 或 null")
    obj: dict[str, Any] = {
        "rule": rule,
        "operation": operation,
        "source": {"kind": source_kind, "source_id": source_id, "owner": owner},
    }
    if target is not None:
        obj["target"] = target
    if value is not None:
        obj["value"] = value
    if duration is not None:
        obj["duration"] = duration
    return obj


def rule_mod(rule: str, operation: str, *, target: str | None = None, value: Any = None,
             source_kind: str = "SKILL", source_id: str | None = None, owner: str | None = None,
             duration: str | None = None) -> dict[str, Any]:
    """RuleModifier 作为 Primitive（可直接放进 trigger.effects）。"""
    return P.rule_modifier(rule_modifier_obj(
        rule, operation, source_kind=source_kind, source_id=source_id, owner=owner,
        target=target, value=value, duration=duration))


# --- §9 效果原语包装（effects/cost 里使用；本模块只表达，不执行） -----------
def draw(player: str = SELF, count: int | None = 1, *, quantity: str | None = None) -> dict[str, Any]:
    return P.zone_mutation(player, zone_from="DRAW_PILE", zone_to="HAND",
                           count=count, quantity=quantity)


def discard_hand(player: str = SELF, count: int | None = 1, *, quantity: str | None = None,
                 target_player: str | None = None) -> dict[str, Any]:
    return P.zone_mutation(player, zone_from="HAND", zone_to="DISCARD_PILE", count=count,
                           quantity=quantity, subtype="DISCARD", target_player=target_player)


def gain_card(player: str = SELF, *, card_def_id: str | None = None, count: int | None = 1,
              quantity: str | None = None, zone_from: str = "TABLE") -> dict[str, Any]:
    return P.zone_mutation(player, zone_from=zone_from, zone_to="HAND",
                           card_def_id=card_def_id, count=count, quantity=quantity)


def give_card(source: str = SELF, target_player: str = OTHER, *, count: int | None = None,
              quantity: str | None = None) -> dict[str, Any]:
    return P.zone_mutation(source, zone_from="HAND", zone_to="HAND", count=count,
                           quantity=quantity, subtype="GIVE", target_player=target_player)


def hp_change(target: str = TARGET, amount: int | None = None, *, amount_expr: str | None = None,
              cause: str | None = None) -> dict[str, Any]:
    return P.resource_mutation(target, "HP", amount, amount_expr=amount_expr,
                               subtype="HP_CHANGE", cause=cause)


def damage(target: str = TARGET, amount: int = 1, *, nature: str | None = None) -> dict[str, Any]:
    p = hp_change(target, -amount, cause="DAMAGE")
    if nature is not None:
        if nature not in ("NORMAL", "FIRE", "THUNDER"):
            _fail("skill_ir.damage", f"nature={nature!r}", "nature ∈ (NORMAL, FIRE, THUNDER)",
                  f"{nature!r}", "伤害属性非法", "IR 无法通过 Schema 校验", "改用受控伤害属性")
        p["value"]["damage_nature"] = nature
    return p


def recover(target: str = TARGET, amount: int = 1) -> dict[str, Any]:
    return hp_change(target, amount, cause="HP_RECOVER")


def add_mark(target: str = SELF, count: int = 1, *, mark_id: str | None = None) -> dict[str, Any]:
    return P.resource_mutation(target, "MARK", count, subtype="MARK_ADD", mark_id=mark_id)


# ----------------------------------------------------------- 文本规范化与数字
_WS_RE = re.compile(r"\s+")
_BRACKET_TABLE = str.maketrans({"［": "【", "］": "】", "[": "【", "]": "】", "〔": "【", "〕": "】"})
# 全角/半角宽度归一（同一字符的不同宽度形式）：，→, ；→; ：→:
# 注意：**不**归一「、」（顿号，as_card_dual 的「A当B、C当D」与 cannot_be_target 的枚举
# 分隔符依赖它），也**不**归一「。」（由 rstrip 单独剥离句末）。仅做文本层归一，不改语义。
_PUNCT_TABLE = str.maketrans({"（": "(", "）": ")", "＋": "+", "－": "-", "–": "-", "—": "-",
                              "，": ",", "；": ";", "：": ":"})
_TRAILING_PUNCT = "。；;."

_CN_DIGITS: Mapping[str, int] = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}


def normalize_text(text: str) -> str:
    """规范化技能原文：去空白、统一括号与全角符号。仅做文本层归一，不改语义。"""
    if not isinstance(text, str) or not text.strip():
        _fail("skill_ir.normalize_text", repr(text), "非空字符串", repr(text),
              "技能原文为空", "该技能无法解析", "补齐技能原文后重跑（§25）")
    return _WS_RE.sub("", text.strip()).translate(_BRACKET_TABLE).translate(_PUNCT_TABLE)


def try_cn_num(token: str) -> int | None:
    """尝试把 token 解析为整数；不是字面数字时返回 None（不猜测）。"""
    t = (token or "").strip()
    if not t:
        return None
    if t.isdigit():
        return int(t)
    if len(t) == 1:
        return _CN_DIGITS.get(t) if t != "十" else 10
    if t[0] == "十" and len(t) == 2 and t[1] in _CN_DIGITS:
        return 10 + _CN_DIGITS[t[1]]
    if len(t) == 2 and t[0] in _CN_DIGITS and t[1] == "十":
        return _CN_DIGITS[t[0]] * 10
    if len(t) == 3 and t[0] in _CN_DIGITS and t[1] == "十" and t[2] in _CN_DIGITS:
        return _CN_DIGITS[t[0]] * 10 + _CN_DIGITS[t[2]]
    return None


def cn_num(token: str) -> int:
    v = try_cn_num(token)
    if v is None:
        _fail("skill_ir.cn_num", f"token={token!r}", "可识别的中文/阿拉伯字面数字", f"{token!r}",
              "数量不是字面数字（原文可能为 X / 任意张 / 等量）", "该片段不能转为数字",
              "改用 amount_expr / quantity 表达式，或按 §24.2 走 Unsupported（§25 禁止猜数字）")
    return v


# ------------------------------------------------------------- 解析上下文
@dataclass
class Ctx:
    """单条技能的解析上下文。registry 为 None 时禁止解析任何需要卡牌引用的片段。"""

    skill_id: str
    skill_name: str
    raw_text: str
    registry: Registry | None = None
    is_locked: bool = False
    kind_from_prefix: str | None = None
    activation_from_prefix: str | None = None

    def card_id(self, name: str) -> str:
        n = name.strip().strip("【】")
        if self.registry is not None:
            c = self.registry.card_by_name.get(n)
            if c is not None:
                return c["card_def_id"]
        _fail("skill_ir.Ctx.card_id", f"技能 {self.skill_id} 引用的卡名={n!r}",
              "命中 Registry.card_by_name（data/卡牌数据/cards.json）", "未命中",
              "技能原文引用的卡牌不在牌库事实中", "该技能无法进入 Executable IR",
              "核对牌库或技能原文；禁止按字面猜 card_def_id（§25/§30）")

    def rm(self, rule: str, operation: str, *, target: str | None = None, value: Any = None,
           duration: str = "PERMANENT") -> dict[str, Any]:
        return rule_mod(rule, operation, target=target, value=value, duration=duration,
                        source_kind="SKILL", source_id=self.skill_id, owner=None)


@dataclass
class ParseFragments:
    """单个解析模式的处理结果。unsupported 非空即整条技能走 Unsupported（§24.2）。"""

    triggers: list[dict[str, Any]] = field(default_factory=list)
    unsupported: list[UnsupportedFragment] = field(default_factory=list)
    confidence: str = "EXACT"
    activation: str | None = None
    skill_kind: str | None = None
    note: str = ""

    def ok(self) -> bool:
        return bool(self.triggers) and not self.unsupported


def _permanent(ctx: Ctx, effects: Sequence[Mapping[str, Any]],
               *, condition: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """持续性规则修正的标准挂载：GAME_START + PERMANENT（模块头已声明该约定）。"""
    return trigger(on_event="GAME_START", condition=condition, effects=effects,
                   timing="AFTER", duration="PERMANENT")


def _instant(ctx: Ctx, on_event: str, effects: Sequence[Mapping[str, Any]], *,
             condition: Mapping[str, Any] | None = None, timing: str = "AFTER") -> dict[str, Any]:
    return trigger(on_event=on_event, condition=condition, effects=effects,
                   timing=timing, duration="THIS_EVENT")


# ------------------------------------------------------------- 解析模式库
@dataclass(frozen=True)
class SkillPattern:
    name: str
    category: str
    regex: re.Pattern[str]
    handler: Any  # Callable[[Ctx, str, re.Match[str]], ParseFragments]
    note: str = ""
    default_activation: str = "OPTIONAL"
    default_kind: str | None = None


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


_SIGN_RE = r"(?P<sign>[+\-])"
_NUM_RE = r"(?P<n>\d+|[一二两三四五六七八九十]+)"
_CARD_RE = r"【[^】]+】"

_SUIT_TO_EN: Mapping[str, str] = {
    "黑桃": "SPADE", "红桃": "HEART", "梅花": "CLUB", "方块": "DIAMOND",
    "红色": "RED", "黑色": "BLACK",
}


def _h_distance_self(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    v = cn_num(m.group("n"))
    if m.group("sign") == "-":
        v = -v
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("DISTANCE_MODIFY", "MODIFY",
                                          target="SELF_TO_OTHERS", value=v)])],
        activation="LOCKED" if ctx.is_locked else "INHERENT",
        note="你计算与其他角色的距离修正")


def _h_distance_other(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    v = cn_num(m.group("n"))
    if m.group("sign") == "-":
        v = -v
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("DISTANCE_MODIFY", "MODIFY",
                                          target="OTHERS_TO_SELF", value=v)])],
        activation="LOCKED" if ctx.is_locked else "INHERENT",
        note="其他角色计算与你的距离修正")


def _h_attack_range(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    v = cn_num(m.group("n"))
    if m.group("sign") == "-":
        v = -v
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("ATTACK_RANGE_MODIFY", "MODIFY", value=v)])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="攻击范围修正")


def _h_hand_limit(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    v = cn_num(m.group("n"))
    if m.group("sign") == "-":
        v = -v
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("HAND_LIMIT_MODIFY", "MODIFY", value=v)])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="手牌上限修正")


def _h_slash_no_distance(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("SLASH_DISTANCE_CHECK", "BYPASS")])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="使用【杀】无距离限制")


def _h_trick_no_distance(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("TRICK_DISTANCE_CHECK", "BYPASS")])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="使用锦囊牌无距离限制")


def _h_slash_unlimited(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("SLASH_UNLIMITED", "FORCE")])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="使用【杀】无次数限制")


def _h_slash_no_distance_and_count(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    return ParseFragments(
        triggers=[_permanent(ctx, [
            ctx.rm("SLASH_DISTANCE_CHECK", "BYPASS"),
            ctx.rm("SLASH_UNLIMITED", "FORCE"),
        ])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="使用【杀】无距离与次数限制")


def _h_slash_extra(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    v = cn_num(m.group("n"))
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("SLASH_ONCE_PER_TURN", "MODIFY", value=v)])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="每回合可用【杀】次数修正")


def _h_slash_extra_target(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    v = cn_num(m.group("n"))
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("SLASH_TARGET_LIMIT", "MODIFY", value=v)])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="【杀】可额外指定目标数")


def _h_suit_treated_as(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    a = _SUIT_TO_EN.get(m.group("a"))
    b = _SUIT_TO_EN.get(m.group("b"))
    if a is None or b is None:
        return ParseFragments(unsupported=[UnsupportedFragment(
            fragment=text, missing_primitive="RuleModifier(SUIT_TREATED_AS) 的目标花色",
            suggested_extension="补充花色/颜色到 Suit 的映射，或扩展 SuitColor 处理")])
    return ParseFragments(
        triggers=[_permanent(ctx, [ctx.rm("SUIT_TREATED_AS", "MODIFY", target=a, value=b)])],
        activation="LOCKED" if ctx.is_locked else "INHERENT", note="花色视为")


def _h_cannot_be_target(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    items = re.findall(_CARD_RE, m.group("items"))
    if not items:
        return ParseFragments(unsupported=[UnsupportedFragment(
            fragment=text, missing_primitive="RuleModifier(CANNOT_BE_TARGET) 的卡牌引用",
            suggested_extension="在正则会话中补充『不能被指定为 … 目标』的卡名抽取")])
    effects: list[dict[str, Any]] = [
        ctx.rm("CANNOT_BE_TARGET", "DISABLE", target=ctx.card_id(c)) for c in items
    ]
    return ParseFragments(
        triggers=[_permanent(ctx, effects)],
        activation="LOCKED" if ctx.is_locked else "INHERENT",
        note="不能被指定为目标：" + "/".join(items))


def _h_become_target_draw(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    card = ctx.card_id(m.group("card"))
    n = cn_num(m.group("n"))
    cond = AND(EQ("event.target", SELF), EQ("event.card.name", card))
    return ParseFragments(
        triggers=[_instant(ctx, "BECOME_TARGET", [draw(SELF, n)], condition=cond, timing="AFTER")],
        activation="OPTIONAL", skill_kind="TRIGGER",
        note=f"成为{card}目标后摸 {n} 张")


def _h_draw_phase_more(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    n = cn_num(m.group("n"))
    cond = AND(phase_is("DRAW"), actor_is_self())
    return ParseFragments(
        triggers=[trigger(on_event="PHASE_START", condition=cond, effects=[draw(SELF, n)],
                          timing="DURING", duration="THIS_PHASE")],
        activation="OPTIONAL", skill_kind="TRIGGER",
        note=f"摸牌阶段可多摸 {n} 张")


def _h_zhiheng(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    cond = AND(phase_is("PLAY"), actor_is_self())
    return ParseFragments(
        triggers=[trigger(
            on_event="PHASE_START", condition=cond,
            cost=[discard_hand(SELF, quantity="任意张")],
            effects=[draw(SELF, quantity="等量")],
            timing="DURING", duration="THIS_PHASE",
            usage_limit=usage_limit("PHASE", 1),
            target_constraint=target_constraint(include_self=True),
        )],
        activation="OPTIONAL", skill_kind="ACTIVE",
        note="出牌阶段限一次：弃任意张，摸等量")


def _h_give_cards(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    cond = AND(phase_is("PLAY"), actor_is_self())
    return ParseFragments(
        triggers=[trigger(
            on_event="PHASE_START", condition=cond,
            effects=[give_card(SELF, OTHER, quantity="任意张")],
            timing="DURING", duration="THIS_PHASE",
            target_constraint=target_constraint(min_targets=1, max_targets=1, include_self=False),
        )],
        activation="OPTIONAL", skill_kind="ACTIVE",
        note="出牌阶段：将任意张手牌交给其他角色")


# ------------------------------------------------- 手牌转化（§9.9/§12/§29-8）
# 『你可以将一张红色牌当【杀】使用』这类转化的价值最高、句式最规则，但解析期**无法**
# 给出虚拟牌的花色与点数（运行时继承来源实体牌），故用 IrVirtualCard（inherit_from_physical）
# 显式表达『继承来源』，来源牌以 CardFilter 表达；禁止在解析期猜测（§25 / §30）。
_QTY_RE = re.compile(r"^(?P<num>\d+|[一二两三四五六七八九十]+)张")
_SUIT_CN: tuple[tuple[str, str], ...] = (
    ("黑桃", "SPADE"), ("红桃", "HEART"), ("梅花", "CLUB"), ("方块", "DIAMOND"),
)
_COLOR_CN: tuple[tuple[str, str], ...] = (("红色", "RED"), ("黑色", "BLACK"))


def _parse_card_filter(ctx: Ctx, desc: str) -> tuple[dict[str, Any] | None, str | None]:
    """把『一张红色手牌』这类来源描述解析为 $defs/CardFilter。

    成功返回 ``(filter, None)``；任何无法安全识别的片段返回 ``(None, 原因)``，
    由调用方走 §24.2 Unsupported（禁止猜测来源牌）。
    """
    d = desc.strip()
    filt: dict[str, Any] = {}
    m = _QTY_RE.match(d)
    if m:
        qty = try_cn_num(m.group("num"))
        if qty is None:
            return None, f"来源张数无法解析：{m.group('num')!r}"
        filt["min_count"] = qty
        filt["max_count"] = qty
        d = d[m.end():]
    if "花色相同" in d:
        filt["same_suit"] = True
        d = d.replace("花色相同", "")
    names = re.findall(_CARD_RE, d)
    if names:
        if len(names) != 1:
            return None, f"来源含多个卡名引用：{names}"
        filt["card_names"] = [names[0].strip("【】")]
        filt["card_def_ids"] = [ctx.card_id(names[0])]
        d = re.sub(_CARD_RE, "", d)
    suits = [en for cn, en in _SUIT_CN if cn in d]
    for cn, _ in _SUIT_CN:
        d = d.replace(cn, "")
    colors = [en for cn, en in _COLOR_CN if cn in d]
    for cn, _ in _COLOR_CN:
        d = d.replace(cn, "")
    if suits:
        filt["suits"] = suits
    if colors:
        filt["colors"] = colors
    if "手牌" in d:
        filt["zone"] = "HAND"
        d = d.replace("手牌", "")
    elif "牌" in d:
        # 『一张红色牌』未限定区域（可能手牌或装备区）——不猜测，留空由运行时判定
        d = d.replace("牌", "")
    residual = d.strip("、,，和与的 ")
    if residual:
        return None, f"无法识别的来源描述片段：{residual!r}"
    if not filt:
        return None, "来源描述为空，无法确定来源牌"
    return filt, None


def _usage_code(tok: str | None) -> str | None:
    if not tok:
        return None
    if "使用" in tok and "打出" in tok:
        return "EITHER_USE_OR_PLAY"
    if tok == "使用":
        return "USE"
    if tok == "打出":
        return "PLAY"
    return None


def _build_conversion(ctx: Ctx, src_desc: str, virt: str, usage: str | None):
    """构造单个转化原语；来源牌不可安全归一或虚拟牌不可解析时返回 Unsupported 片段。"""
    filt, why = _parse_card_filter(ctx, src_desc)
    if filt is None:
        return None, UnsupportedFragment(
            fragment=f"{src_desc}当{virt}",
            missing_primitive="Transformation（手牌转化：来源牌无法安全归一为 CardFilter）",
            suggested_extension=f"补充来源描述解析后重跑；原因：{why}")
    virt_def = ctx.card_id(virt)  # 未命中 Registry 即抛 §25 错误，禁止按字面猜 card_def_id
    vc = {
        "virtual_name": virt.strip("【】"),
        "card_def_id": virt_def,
        "inherit_from_physical": True,
        "source_filter": filt,
        "transformation_source": {"kind": "SKILL", "source_id": ctx.skill_id},
    }
    prim = P.ir_transformation(source_filter=filt, virtual_card=vc,
                               transformation_source=ctx.skill_id, usage=usage)
    return prim, None


def _h_as_card_use(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    """单式：『你可以将一张X牌当【Y】使用(或打出)』。"""
    src = m.group("src")
    virt = m.group("virt")
    usage = _usage_code(m.group("usage"))
    prim, bad = _build_conversion(ctx, src, virt, usage)
    if bad is not None:
        return ParseFragments(unsupported=[bad])
    return ParseFragments(
        triggers=[_permanent(ctx, [prim])],
        activation="LOCKED" if ctx.is_locked else "OPTIONAL",
        note=f"手牌转化：{src} 当 {virt}" + (f"（{usage}）" if usage else ""))


def _h_as_card_dual(ctx: Ctx, text: str, m: re.Match[str]) -> ParseFragments:
    """双式：『你可以将A当B、C当D使用(或打出)』（如龙胆）。"""
    usage = _usage_code(m.group("usage"))
    pairs = [(m.group("src1"), m.group("v1")), (m.group("src2"), m.group("v2"))]
    effects: list[dict[str, Any]] = []
    for src, virt in pairs:
        prim, bad = _build_conversion(ctx, src, virt, usage)
        if bad is not None:
            return ParseFragments(unsupported=[bad])
        effects.append(prim)
    return ParseFragments(
        triggers=[_permanent(ctx, effects)],
        activation="LOCKED" if ctx.is_locked else "OPTIONAL",
        note="双向手牌转化：" + "；".join(f"{s}当{v}" for s, v in pairs))


# --------------------------------------------------------------- 模式注册表
# 说明：本表是「已覆盖技能句式」的封闭清单。未命中任何模式的技能**不会**被
# 猜测性解析，而是按 §24.2 走 Unsupported（缺原语 / 建议扩展 / 影响范围）。
_NUM = r"\d+|[一二两三四五六七八九十]+"
_SIGNED_NUM = rf"(?P<sign>[+\-])?(?P<n>{_NUM})"

PATTERNS: list[SkillPattern] = [
    SkillPattern(
        name="slash_no_distance_and_count", category="RULE_MODIFIER",
        regex=_rx(rf"^你使用【杀】无(?:距离和次数|次数和距离)限制$"),
        handler=_h_slash_no_distance_and_count,
        note="使用【杀】无距离与次数限制", default_activation="INHERENT"),
    SkillPattern(
        name="slash_no_distance", category="RULE_MODIFIER",
        regex=_rx(r"^你使用【杀】无距离限制$"),
        handler=_h_slash_no_distance,
        note="使用【杀】无距离限制", default_activation="INHERENT"),
    SkillPattern(
        name="trick_no_distance", category="RULE_MODIFIER",
        regex=_rx(r"^你使用锦囊牌无距离限制$"),
        handler=_h_trick_no_distance,
        note="使用锦囊牌无距离限制", default_activation="INHERENT"),
    SkillPattern(
        name="slash_unlimited", category="RULE_MODIFIER",
        regex=_rx(r"^你使用【杀】无次数限制$"),
        handler=_h_slash_unlimited,
        note="使用【杀】无次数限制", default_activation="INHERENT"),
    SkillPattern(
        name="slash_extra_target", category="RULE_MODIFIER",
        regex=_rx(rf"^你使用【杀】可以额外指定(?P<n>{_NUM})(?:名|个)目标$"),
        handler=_h_slash_extra_target,
        note="【杀】可额外指定目标数", default_activation="INHERENT"),
    SkillPattern(
        name="slash_extra", category="RULE_MODIFIER",
        regex=_rx(rf"^你使用【杀】的次数上限{_SIGNED_NUM}$"),
        handler=_h_slash_extra,
        note="每回合可用【杀】次数修正", default_activation="INHERENT"),
    SkillPattern(
        name="attack_range", category="RULE_MODIFIER",
        regex=_rx(rf"^你的攻击范围{_SIGNED_NUM}$"),
        handler=_h_attack_range,
        note="攻击范围修正", default_activation="INHERENT"),
    SkillPattern(
        name="hand_limit", category="RULE_MODIFIER",
        regex=_rx(rf"^你的手牌上限{_SIGNED_NUM}$"),
        handler=_h_hand_limit,
        note="手牌上限修正", default_activation="INHERENT"),
    SkillPattern(
        name="distance_self", category="RULE_MODIFIER",
        regex=_rx(rf"^你计算与其他角色的距离{_SIGNED_NUM}$"),
        handler=_h_distance_self,
        note="你计算与其他角色的距离修正", default_activation="INHERENT"),
    SkillPattern(
        name="distance_other", category="RULE_MODIFIER",
        regex=_rx(rf"^其他角色计算与你的距离{_SIGNED_NUM}$"),
        handler=_h_distance_other,
        note="其他角色计算与你的距离修正", default_activation="INHERENT"),
    SkillPattern(
        name="suit_treated_as", category="RULE_MODIFIER",
        regex=_rx(r"^你的(?P<a>黑桃|红桃|梅花|方块|红色|黑色)(?:花色)?的?牌(?:均)?(?:视为|当作)(?P<b>黑桃|红桃|梅花|方块|红色|黑色)(?:花色)?(?:的牌)?$"),
        handler=_h_suit_treated_as,
        note="花色/颜色视为", default_activation="INHERENT"),
    SkillPattern(
        name="cannot_be_target", category="RULE_MODIFIER",
        regex=_rx(r"^你不能(?:被(?:选择为|指定为)?|成为)(?P<items>(?:【[^】]+】[或和、]?)+)(?:的)?目标$"),
        handler=_h_cannot_be_target,
        note="不能被指定为目标", default_activation="INHERENT"),
    SkillPattern(
        name="become_target_draw", category="TRIGGER",
        regex=_rx(rf"^当你成为(?P<card>【[^】]+】)的目标后,?你可以摸(?P<n>{_NUM})张牌$"),
        handler=_h_become_target_draw,
        note="成为指定牌目标后摸牌", default_activation="OPTIONAL", default_kind="TRIGGER"),
    SkillPattern(
        name="draw_phase_more", category="TRIGGER",
        regex=_rx(rf"^摸牌阶段,?你可以多摸(?P<n>{_NUM})张牌$"),
        handler=_h_draw_phase_more,
        note="摸牌阶段多摸", default_activation="OPTIONAL", default_kind="TRIGGER"),
    SkillPattern(
        name="zhiheng", category="ACTIVE",
        regex=_rx(r"^出牌阶段限一次,?你可以弃置任意张牌,?然后摸等量的牌$"),
        handler=_h_zhiheng,
        note="出牌阶段限一次：弃任意张摸等量", default_activation="OPTIONAL", default_kind="ACTIVE"),
    SkillPattern(
        name="give_cards", category="ACTIVE",
        regex=_rx(r"^出牌阶段,?你可以将任意张手牌交给(?:其他|一名其他|一名)角色$"),
        handler=_h_give_cards,
        note="出牌阶段交给其他角色手牌", default_activation="OPTIONAL", default_kind="ACTIVE"),
    # ⚠ 注册顺序依赖：as_card_dual 必须早于 as_card_use。否则单式的 `.+?当【..】`
    #   会把龙胆『将一张【杀】当【闪】、【闪】当【杀】使用或打出』误吞为单次转化。
    SkillPattern(
        name="as_card_dual", category="TRANSFORMATION",
        regex=_rx(r"^你可以将(?P<src1>.+?)当(?P<v1>【[^】]+】)、(?P<src2>.+?)当(?P<v2>【[^】]+】)(?P<usage>使用或打出|打出或使用|使用|打出)?$"),
        handler=_h_as_card_dual,
        note="双向手牌转化（A当B、C当D）", default_activation="OPTIONAL", default_kind="CONVERT"),
    SkillPattern(
        name="as_card_use", category="TRANSFORMATION",
        regex=_rx(r"^你可以将(?P<src>.+?)当(?:作)?(?P<virt>【[^】]+】)(?P<usage>使用或打出|打出或使用|使用|打出)?$"),
        handler=_h_as_card_use,
        note="手牌转化（来源牌当某牌使用/打出）", default_activation="OPTIONAL", default_kind="CONVERT"),
]

PATTERN_NAMES: tuple[str, ...] = tuple(p.name for p in PATTERNS)

# --------------------------------------------------------------- 技能前缀剥离
# 仅剥离 SKILL_KINDS 能表达的类别前缀；其余前缀（如「主公技」「隐匿技」）**不剥离**，
# 使其自然落入 Unsupported，避免 §25 禁止的静默丢弃。
_PREFIX_TO_KIND: tuple[tuple[str, str], ...] = (
    ("锁定技", "LOCKED"),
    ("觉醒技", "AWAKEN"),
    ("限定技", "LIMITED"),
    ("使命技", "MISSION"),
    ("转换技", "CONVERT"),
)


def _strip_prefixes(text: str) -> tuple[str, str | None, bool]:
    """剥离可表达的类别前缀，返回 (正文, 技能类别, 是否锁定技)。"""
    body = text
    kind: str | None = None
    locked = False
    changed = True
    while changed:
        changed = False
        for pfx, k in _PREFIX_TO_KIND:
            if body.startswith(pfx):
                body = body[len(pfx):].lstrip("，,：:;；")
                if kind is None:
                    kind = k
                if k == "LOCKED":
                    locked = True
                changed = True
                break
    return body, kind, locked


# 公开别名：Pattern Parser 与 Semantic Compiler 必须共用同一套前缀剥离规则，
# 否则两条路径会对同一技能得出不同的 skill_kind / activation（违反「同一 Schema」约束）。
strip_skill_prefixes = _strip_prefixes


# ----------------------------------------------------------- §24 三道校验
def validate_ir(ir: Mapping[str, Any]) -> None:
    """第一道：$defs/SkillIR Schema 校验。缺失校验器即停止（§24/§25）。"""
    if SKILL_IR_VALIDATOR is None:
        _fail("skill_ir.validate_ir", "jsonschema 校验器不可用",
              "可用的 Draft202012Validator", "None",
              "运行环境缺少 jsonschema", "无法完成 §24 强制校验环节",
              "pip install jsonschema 后重跑；禁止跳过校验继续执行", need_ir="是")
    errors = sorted(SKILL_IR_VALIDATOR.iter_errors(dict(ir)), key=lambda e: list(e.path))
    if errors:
        first = errors[0]
        loc = "/".join(str(p) for p in first.path) or "(root)"
        _fail("skill_ir.validate_ir", f"skill_id={ir.get('skill_id')!r}",
              "$defs/SkillIR 校验通过", f"{first.message} @ {loc}（共 {len(errors)} 处）",
              "IR 结构与 Schema 不符", "该技能 IR 不可进入 Executable IR",
              f"修正 IR 结构 @ {loc}；若属表达力不足则按 §29 先修 Schema", need_ir="是")


def _iter_condition_ops(cond: Mapping[str, Any] | None):
    if not cond:
        return
    yield cond.get("op")
    for sub in cond.get("operands", []) or []:
        yield from _iter_condition_ops(sub)


def consistency_check(ir: Mapping[str, Any]) -> list[str]:
    """第二道：Rule Consistency Check（Schema 之外的一致性约束）。返回问题列表。"""
    problems: list[str] = []
    kind = ir.get("skill_kind")
    activation = ir.get("activation")
    if kind == "LOCKED" and activation not in ("LOCKED", "COMPULSORY"):
        problems.append(f"锁定技要求 activation ∈ (LOCKED, COMPULSORY)，实际 {activation!r}")

    for i, tr in enumerate(ir.get("triggers", []), 1):
        ev = tr.get("on_event")
        if ev not in EVENT_TYPES:
            problems.append(f"trigger#{i}.on_event={ev!r} 不在 Event.type 枚举内")
        dur = tr.get("duration")
        if dur == "PERMANENT" and ev != "GAME_START":
            problems.append(f"trigger#{i} 声明 PERMANENT 却挂在 {ev!r} 上（约定：持续修正须挂 GAME_START）")
        for cond_op in _iter_condition_ops(tr.get("condition")):
            if cond_op is not None and cond_op not in CONDITION_OPS:
                problems.append(f"trigger#{i}.condition.op={cond_op!r} 不在受控算子内")
        for bucket in ("cost", "effects"):
            for j, prim in enumerate(tr.get(bucket, []) or [], 1):
                if prim.get("kind") not in P.PRIMITIVE_KINDS:
                    problems.append(f"trigger#{i}.{bucket}#{j}.kind={prim.get('kind')!r} 不是合法原语")
                    continue
                if prim.get("kind") == "RuleModifier":
                    rm = (prim.get("value") or {}).get("rule_modifier") or {}
                    if rm.get("rule") not in RULE_NAMES:
                        problems.append(f"trigger#{i}.{bucket}#{j} RuleModifier.rule={rm.get('rule')!r} 不在受控规则名内")
                    if rm.get("operation") not in RULE_OPERATIONS:
                        problems.append(f"trigger#{i}.{bucket}#{j} RuleModifier.operation={rm.get('operation')!r} 不在受控操作内")
        if tr.get("usage_limit") is not None:
            ul = tr["usage_limit"]
            if ul.get("scope") not in USAGE_SCOPES:
                problems.append(f"trigger#{i}.usage_limit.scope={ul.get('scope')!r} 不在受控作用域内")
    return problems


# --------------------------------------------------------------- 单技能解析
@dataclass
class ParseResult:
    skill_id: str
    status: str  # PARSED | UNSUPPORTED
    ir: dict[str, Any] | None = None
    unsupported: UnsupportedRule | None = None
    error: ErrorReport | None = None
    note: str = ""

    def render(self) -> str:
        if self.status == "PARSED":
            return f"[PARSED] {self.skill_id} :: {self.note}"
        if self.unsupported is not None:
            return self.unsupported.render()
        if self.error is not None:
            return self.error.render()
        return f"[UNSUPPORTED] {self.skill_id}"


# ------------------------------------------------- §24.2 未命中技能的诊断分类
# 目的：技能未命中任何 PATTERNS 时，仍必须按 §24.2 输出「无法映射部分 / 当前缺失原语 /
# 建议扩展 / 影响范围」。以下按**子句**做词法归类，仅用于生成诊断报告。
# 严格约束：此处绝不构造任何 IR（§24.2「禁止静默猜测」），只报告缺口。
_DIAG_SPLIT = re.compile(r"[。;,；]")
_DIAG_COND = re.compile(r"^(若|如果|除非|只要|当你的|当场上有)")
_DIAG_USAGE = re.compile(r"^(?:每|限|至多)|^[^,]{0,6}限[一\d]?次")
_DIAG_TIMING = re.compile(
    r"^(回合|出牌阶段|准备阶段|判定阶段|摸牌阶段|弃牌阶段|结束阶段|当|每当|在你|"
    r"一名角色|此阶段|此回合|场上|有角色)|时$|后$|前$")
# 效果子句线索 → 缺失原语（顺序敏感：更具体的模式在前）
_DIAG_CUES: tuple[tuple[str, Any], ...] = tuple(
    (kind, re.compile(pat)) for kind, pat in (
        ("Transformation", r"视为|当作|当做|作为|转化|重铸"),
        ("CharacterMutation", r"变身为|替换|变身|复活|翻面|改变性别|变更势力|变更武将|武将牌"),
        ("TopologyMutation", r"座位|座次|位置|顺序|阵营"),
        ("PhaseMutation", r"阶段|回合|跳过|额外.{0,4}(回合|阶段)|增加.{0,4}阶段"),
        ("SkillMutation", r"技能|觉醒|视为拥有|获得.{0,6}技能|失去.{0,6}技能|废除"),
        ("RuleModifier", r"距离|攻击范围|手牌上限|不能成为|无法成为|无视|无距离|"
                         r"不能使用|限制|合法|目标数|上限"),
        ("ZoneMutation", r"摸|弃置|弃|获得|交给|置于|移出|移入|放入|牌堆|手牌|"
                         r"装备区|判定区|区域|收回|扣置"),
        ("ResourceMutation", r"体力|伤害|回复|受到|失去|护甲|标记|拼点"),
        ("PersistentEffect", r"持续|直到|永久|本局|始终|一直"),
        ("Event", r"结算|时机|触发|响应|窗口|事件"),
    ))


def _split_clauses(body: str) -> list[str]:
    return [p.strip() for p in _DIAG_SPLIT.split(body) if p.strip()]


def _diagnose_clause(clause: str) -> UnsupportedFragment:
    if _DIAG_COND.match(clause):
        return UnsupportedFragment(clause, "Condition DSL（条件谓词未收录）",
                                   "在 condition() 增加该谓词的受控字段后新增解析模式")
    if _DIAG_USAGE.search(clause):
        return UnsupportedFragment(clause, "UsageLimit（使用次数限制未收录）",
                                   "在 usage_limit() 增加该限次表达对应的解析模式")
    if _DIAG_TIMING.search(clause):
        return UnsupportedFragment(clause, "Event（触发时机未收录）",
                                   "在 trigger() 增加该时机的受控事件类型后新增解析模式")
    for kind, rx in _DIAG_CUES:
        if rx.search(clause):
            return UnsupportedFragment(clause, f"{kind}（模式库未覆盖该子句）",
                                       f"按 §9 新增 {kind} 子句解析模式")
    return UnsupportedFragment(clause, "（未识别子句语义，需人工标注）",
                               "人工标注该子句对应原语后补充解析模式（§24.2 禁止猜测）")


def _diagnose_fragments(body: str) -> list[UnsupportedFragment]:
    """把未命中技能的正文切成子句，逐句给出缺失原语与建议扩展（§24.2）。"""
    return [_diagnose_clause(c) for c in _split_clauses(body)]


def parse_skill(skill_id: str, text: str, *, skill_name: str | None = None,
                registry: Registry | None = None) -> ParseResult:
    """技能原文 → IR。命中模式且三道校验全过才返回 PARSED；否则返回 §24.2 报告。"""
    text_n = normalize_text(text)
    bare = text_n.rstrip(_TRAILING_PUNCT).strip()
    body, kind_from_prefix, locked = _strip_prefixes(bare)
    if not body:
        return ParseResult(skill_id, "UNSUPPORTED", unsupported=UnsupportedRule(
            skill_id, text, reason="剥离技能类别前缀后正文为空，无可解析内容"))

    ctx = Ctx(skill_id=skill_id, skill_name=skill_name or "", raw_text=text,
              registry=registry, is_locked=locked, kind_from_prefix=kind_from_prefix)

    for pat in PATTERNS:
        m = pat.regex.fullmatch(body)
        if not m:
            continue
        try:
            frag = pat.handler(ctx, body, m)
        except SkillIRError as exc:
            return ParseResult(skill_id, "UNSUPPORTED", error=exc.report,
                               unsupported=UnsupportedRule(
                                   skill_id, text,
                                   reason=f"模式 {pat.name} 处理时触发 §25 错误，按停止处理"))
        if frag.unsupported:
            return ParseResult(skill_id, "UNSUPPORTED",
                               unsupported=UnsupportedRule(skill_id, text,
                                                           fragments=list(frag.unsupported),
                                                           reason=f"模式 {pat.name} 命中，但存在无法映射片段"))
        activation = frag.activation or pat.default_activation
        skill_kind = frag.skill_kind or kind_from_prefix or pat.default_kind
        try:
            ir = skill_ir(skill_id, activation, frag.triggers, skill_kind=skill_kind,
                          skill_name=skill_name, raw_text=text, parse_confidence=frag.confidence)
            validate_ir(ir)
        except SkillIRError as exc:
            return ParseResult(skill_id, "UNSUPPORTED", error=exc.report,
                               unsupported=UnsupportedRule(
                                   skill_id, text,
                                   reason="IR 未通过 $defs/SkillIR Schema 校验（§24 第一道）"))
        problems = consistency_check(ir)
        if problems:
            return ParseResult(skill_id, "UNSUPPORTED", unsupported=UnsupportedRule(
                skill_id, text, reason="一致性校验未通过（§24 第二道）：" + "；".join(problems)))
        return ParseResult(skill_id, "PARSED", ir=ir, note=f"{pat.name}｜{frag.note}")

    return ParseResult(skill_id, "UNSUPPORTED", unsupported=UnsupportedRule(
        skill_id, text,
        fragments=_diagnose_fragments(body),
        reason=f"未命中任何已注册解析模式（共 {len(PATTERNS)} 个）",
        impact="该技能不可进入 Executable IR；涉及该技能的决策点不得进入训练集"))


def compile_skill(skill: Mapping[str, Any], registry: Registry | None = None) -> ParseResult:
    """解析并把结果写回 SkillTemplate（仅写 parsed_ir / ir_status，保持 Schema 兼容）。"""
    res = parse_skill(skill["skill_id"], skill["text"],
                      skill_name=skill.get("name"), registry=registry)
    target = skill if isinstance(skill, dict) else None
    if target is not None:
        target["parsed_ir"] = res.ir if res.status == "PARSED" else None
        target["ir_status"] = res.status
    return res


# ------------------------------------------------- §24.1 每技能自动测试骨架
TEST_CATEGORIES: tuple[str, ...] = (
    "CAN_ACTIVATE", "CANNOT_ACTIVATE", "WRONG_PHASE", "USAGE_EXHAUSTED",
    "ILLEGAL_TARGET", "LIFECYCLE_ENDED", "MULTI_TARGET", "NESTED_EVENT",
)

_TEST_TEMPLATE: Mapping[str, tuple[dict[str, Any], str]] = {
    "CAN_ACTIVATE": (
        {"matching_event": True, "condition_holds": True, "usage_remaining": True},
        "按 activation 生成决策窗口：OPTIONAL→可选发动；COMPULSORY/LOCKED→自动发动"),
    "CANNOT_ACTIVATE": (
        {"matching_event": True, "condition_holds": False},
        "条件不成立 → 不发动"),
    "WRONG_PHASE": (
        {"matching_event": True, "condition_holds": True, "current_phase": "非本技能限定阶段"},
        "阶段不符 → 不发动"),
    "USAGE_EXHAUSTED": (
        {"matching_event": True, "condition_holds": True, "usage_remaining": False},
        "次数耗尽 → 不可发动"),
    "ILLEGAL_TARGET": (
        {"matching_event": True, "condition_holds": True, "target_legal": False},
        "目标非法 → 不可指定/不可发动"),
    "LIFECYCLE_ENDED": (
        {"matching_event": True, "condition_holds": True, "duration_active": False},
        "生命周期结束后不再触发"),
    "MULTI_TARGET": (
        {"matching_event": True, "condition_holds": True, "target_count": "多目标边界"},
        "按 target_constraint 的 min/max 校验多目标"),
    "NESTED_EVENT": (
        {"matching_event": True, "condition_holds": True, "nested": True},
        "嵌套事件中不得二次发动（防递归）"),
}


def generate_skill_tests(ir: Mapping[str, Any]) -> list[dict[str, Any]]:
    """为一条 SkillIR 生成 §24.1 的 8 类自动测试用例骨架（每 trigger 一组）。"""
    sid = ir["skill_id"]
    tests: list[dict[str, Any]] = []
    for i, tr in enumerate(ir.get("triggers", []), 1):
        for cat in TEST_CATEGORIES:
            given, expected = _TEST_TEMPLATE[cat]
            case: dict[str, Any] = {
                "test_id": f"{sid}#t{i}#{cat}",
                "category": cat,
                "skill_id": sid,
                "trigger_index": i,
                "on_event": tr.get("on_event"),
                "activation": ir.get("activation"),
                "condition": tr.get("condition"),
                "expected": expected,
                "given": dict(given),
            }
            if tr.get("usage_limit") is not None:
                case["usage_limit"] = tr["usage_limit"]
            if tr.get("target_constraint") is not None:
                case["target_constraint"] = tr["target_constraint"]
            if tr.get("duration") is not None:
                case["duration"] = tr["duration"]
            tests.append(case)
    return tests


# ----------------------------------------------------------------- 批量解析
@dataclass
class BatchReport:
    total: int = 0
    parsed: list[str] = field(default_factory=list)
    unsupported: list[UnsupportedRule] = field(default_factory=list)
    errors: list[ErrorReport] = field(default_factory=list)

    @property
    def coverage(self) -> float:
        return (len(self.parsed) / self.total) if self.total else 0.0

    def summary(self) -> str:
        return (f"技能总数 {self.total}｜PARSED {len(self.parsed)}｜"
                f"UNSUPPORTED {len(self.unsupported)}｜§25 错误 {len(self.errors)}｜"
                f"覆盖率 {self.coverage:.1%}")

    def to_json(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "parsed": list(self.parsed),
            "unsupported": [u.to_json() for u in self.unsupported],
            "errors": [e.to_json() for e in self.errors],
            "coverage": self.coverage,
        }


def parse_all_skills(registry: Registry, *, limit: int | None = None) -> BatchReport:
    """对 Registry 中的全部（或前 limit 条）技能做端到端解析与三道校验。"""
    rep = BatchReport()
    skills = registry.skills[:limit] if limit is not None else registry.skills
    for s in skills:
        rep.total += 1
        res = parse_skill(s["skill_id"], s["text"], skill_name=s.get("name"), registry=registry)
        if res.status == "PARSED":
            rep.parsed.append(s["skill_id"])
            continue
        if res.unsupported is not None:
            rep.unsupported.append(res.unsupported)
        if res.error is not None:
            rep.errors.append(res.error)
    return rep


def compile_all_skills(registry: Registry, *, limit: int | None = None) -> BatchReport:
    """解析并把结果写回 registry.skills（parsed_ir / ir_status）。"""
    rep = BatchReport()
    skills = registry.skills[:limit] if limit is not None else registry.skills
    for s in skills:
        rep.total += 1
        res = compile_skill(s, registry=registry)
        if res.status == "PARSED":
            rep.parsed.append(s["skill_id"])
            continue
        if res.unsupported is not None:
            rep.unsupported.append(res.unsupported)
        if res.error is not None:
            rep.errors.append(res.error)
    return rep

