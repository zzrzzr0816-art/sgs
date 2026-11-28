# -*- coding: utf-8 -*-
"""§9 十二类通用原语（Primitive）的数据形态、严格构造与校验。

十二类：
    Event             发生了什么
    StateMutation     普通状态变化
    ResourceMutation  HP / MAX_HP / ARMOR / MARK / USAGE_COUNT / SKILL_RESOURCE
    ZoneMutation      HAND / EQUIPMENT / JUDGEMENT / DRAW_PILE / DISCARD_PILE / TABLE / SPECIAL_ZONE
    PhaseMutation     SKIP / INSERT / EXTRA / REPEAT / REPLACE / END_PHASE_EARLY
    TopologyMutation  座次 / 距离 / 相邻关系变化
    SkillMutation     ADD / REMOVE / DISABLE / ENABLE / COPY / TEMPORARY_GRANT
    RuleModifier      规则修改
    Transformation    保留 physical_card / virtual_card / original_* / transformation_source
    PersistentEffect  延时锦囊 / 持续状态 / 未来触发器
    Duration          THIS_EVENT … CUSTOM_CONDITION（8 值）
    CharacterMutation §10 武将替换/变身

原则（§25 / §30）：构造必须显式给出全部字段；缺失即报错，禁止填默认值继续跑。
本模块只负责**数据形态与结构合法性**；牌面语义合法性属于 §14 规则层。
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

PRIMITIVE_KINDS: tuple[str, ...] = (
    "Event", "StateMutation", "ResourceMutation", "ZoneMutation", "PhaseMutation",
    "TopologyMutation", "SkillMutation", "RuleModifier", "Transformation", "PersistentEffect",
    "Duration", "CharacterMutation",
)

ZONES: tuple[str, ...] = (
    "HAND", "EQUIPMENT", "JUDGEMENT", "DRAW_PILE", "DISCARD_PILE", "TABLE", "SPECIAL_ZONE",
)

# §9.5 的六种阶段变动。文档示例写作 type=SKIP，此处统一规范化为 *_PHASE 全称。
PHASE_MOVEMENTS: tuple[str, ...] = (
    "SKIP_PHASE", "INSERT_PHASE", "EXTRA_PHASE", "REPEAT_PHASE", "REPLACE_PHASE", "END_PHASE_EARLY",
)
PHASE_MOVEMENT_ALIASES: Mapping[str, str] = {
    "SKIP": "SKIP_PHASE", "INSERT": "INSERT_PHASE", "EXTRA": "EXTRA_PHASE",
    "REPEAT": "REPEAT_PHASE", "REPLACE": "REPLACE_PHASE", "END_EARLY": "END_PHASE_EARLY",
}

SKILL_MUTATIONS: tuple[str, ...] = ("ADD", "REMOVE", "DISABLE", "ENABLE", "COPY", "TEMPORARY_GRANT")

RESOURCE_TARGETS: tuple[str, ...] = (
    "HP", "MAX_HP", "ARMOR", "MARK", "USAGE_COUNT", "SKILL_RESOURCE",
)

# §9.11 八个生命周期取值
DURATIONS: tuple[str, ...] = (
    "THIS_EVENT", "THIS_CARD", "THIS_PHASE", "THIS_TURN",
    "UNTIL_NEXT_TURN", "UNTIL_SOURCE_DIES", "PERMANENT", "CUSTOM_CONDITION",
)

TOPOLOGY_MUTATIONS: tuple[str, ...] = ("SWAP_SEAT", "REORDER_SEATS")

# §9.9 手牌转化必须保留的六项
TRANSFORMATION_PRESERVED: tuple[str, ...] = (
    "physical_card", "virtual_card", "original_suit", "original_rank",
    "original_type", "transformation_source",
)

CHARACTER_MUTATION_TYPES: tuple[str, ...] = (
    "REPLACE_GENERAL", "TRANSFORM_GENERAL", "RESTORE_GENERAL", "CHANGE_GENDER",
    "CHANGE_KINGDOM", "CHANGE_NAME", "CHANGE_BASE_MAX_HP", "CHANGE_GENERAL_TEMPLATE",
)

PHASES: tuple[str, ...] = ("PREPARE", "JUDGE", "DRAW", "PLAY", "DISCARD", "FINISH")

# 某些必需字段允许用「显式表达式」替代字面值（§25：技能原文里的数量常为 X / 任意张 / 等量，
# 既不能填默认数字，也不能丢弃；因此要求给出非空的表达式字符串而非默认值）。
FIELD_ALTERNATIVES: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "ResourceMutation": {"amount": ("amount_expr",)},
}

# 每类原语的必需字段（值位于 Primitive.value 内）
REQUIRED_FIELDS: Mapping[str, tuple[str, ...]] = {
    "Event": ("event_type",),
    "StateMutation": ("subtype",),
    "ResourceMutation": ("subtype", "target", "amount"),
    "ZoneMutation": ("player",),
    "PhaseMutation": ("subtype", "target"),
    "TopologyMutation": ("subtype",),
    "SkillMutation": ("subtype", "target", "skill_id"),
    "RuleModifier": ("rule_modifier",),
    "Transformation": ("virtual",),
    "PersistentEffect": ("subtype", "duration"),
    "Duration": ("duration",),
    "CharacterMutation": ("character_mutation",),
}


class PrimitiveError(ValueError):
    """原语构造/校验失败。对应 §25『必须停止』。"""


# --------------------------------------------------------------- 通用构造
def primitive(kind: str, **value: Any) -> dict[str, Any]:
    """构造一个原语对象。kind 必须属于十二类，且 value 必须满足该类必需字段。"""
    if kind not in PRIMITIVE_KINDS:
        raise PrimitiveError(f"未知原语类型 {kind!r}，合法值 {PRIMITIVE_KINDS}（§25）")
    p = {"kind": kind, "value": dict(value)}
    validate_primitive(p)
    return p


def _norm_phase_movement(raw: str) -> str:
    if raw in PHASE_MOVEMENTS:
        return raw
    if raw in PHASE_MOVEMENT_ALIASES:
        return PHASE_MOVEMENT_ALIASES[raw]
    raise PrimitiveError(f"未知阶段变动 {raw!r}，合法值 {PHASE_MOVEMENTS} 或别名 {tuple(PHASE_MOVEMENT_ALIASES)}")


# --------------------------------------------------------------- 各类构造器
def event(event_type: str, **extra: Any) -> dict[str, Any]:
    return primitive("Event", event_type=event_type, **extra)


def state_mutation(subtype: str, **extra: Any) -> dict[str, Any]:
    return primitive("StateMutation", subtype=subtype, **extra)


def resource_mutation(
    target: str, resource: str, amount: int | None = None, *,
    amount_expr: str | None = None, subtype: str | None = None, **extra: Any
) -> dict[str, Any]:
    """resource 取六种资源之一；amount 可为负（减少）。

    amount 与 amount_expr 至少给出一个：字面量用 amount（int），
    原文为 X / 等量 / 已损失体力值等表达式时用 amount_expr（非空字符串，§25 禁止填默认值）。
    """
    if resource not in RESOURCE_TARGETS:
        raise PrimitiveError(f"未知资源 {resource!r}，合法值 {RESOURCE_TARGETS}")
    if amount is None:
        if not (isinstance(amount_expr, str) and amount_expr.strip()):
            raise PrimitiveError("ResourceMutation 必须给出整数 amount 或非空 amount_expr（§25）")
    elif not isinstance(amount, int) or isinstance(amount, bool):
        raise PrimitiveError(f"amount 必须是整数，得到 {amount!r}")
    return primitive("ResourceMutation", subtype=subtype or resource, target=target,
                     amount=amount, amount_expr=amount_expr, resource=resource, **extra)


def zone_mutation(
    player: str,
    *,
    zone_from: str | None,
    zone_to: str | None,
    card_def_id: str | None = None,
    virtual: dict[str, Any] | None = None,
    count: int | None = None,
    quantity: str | None = None,
    subtype: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """牌区域变化。zone_from / zone_to 至少一个非空，且取值属于七种区域。

    牌的量：字面量用 count（int）；原文为 X / 任意张 / 等量 时用 quantity（非空表达式字符串）。
    """
    for name, z in (("zone_from", zone_from), ("zone_to", zone_to)):
        if z is not None and z not in ZONES:
            raise PrimitiveError(f"{name}={z!r} 非法，合法值 {ZONES}")
    if zone_from is None and zone_to is None:
        raise PrimitiveError("zone_from 与 zone_to 不能同时为空（§25）")
    if card_def_id is None and virtual is None and count is None and quantity is None:
        raise PrimitiveError("ZoneMutation 必须指明具体牌（card_def_id 或 virtual）或 count/quantity（§25）")
    if quantity is not None and not (isinstance(quantity, str) and quantity.strip()):
        raise PrimitiveError(f"ZoneMutation.quantity 必须是非空表达式字符串，得到 {quantity!r}（§25）")
    # subtype 可选：Schema 规定「若出现则必须是非空字符串」，故为 None 时**不写入该键**
    # （与 Event 一致），避免 value.subtype=null 触发 Schema 校验失败（§24 第一道）。
    value: dict[str, Any] = {
        "player": player, "zone_from": zone_from, "zone_to": zone_to,
        "card_def_id": card_def_id, "virtual": virtual, "count": count, "quantity": quantity,
    }
    if subtype is not None:
        value["subtype"] = subtype
    value.update(extra)
    return primitive("ZoneMutation", **value)


def phase_mutation(movement: str, phase: str, *, scope: str | None = None, **extra: Any) -> dict[str, Any]:
    """阶段变动。movement 可为 SKIP 等别名；phase 为六阶段之一。"""
    mv = _norm_phase_movement(movement)
    if phase not in PHASES:
        raise PrimitiveError(f"未知阶段 {phase!r}，合法值 {PHASES}")
    return primitive("PhaseMutation", subtype=mv, movement=mv, target=phase, scope=scope, **extra)


def topology_mutation(subtype: str, players: Iterable[str], **extra: Any) -> dict[str, Any]:
    """座次变化。players 为涉及的 2 名或 4 名 Player ID；换座后须重算距离（§9.6）。"""
    if subtype not in TOPOLOGY_MUTATIONS:
        raise PrimitiveError(f"未知拓扑变动 {subtype!r}，合法值 {TOPOLOGY_MUTATIONS}")
    plist = list(players)
    need = 2 if subtype == "SWAP_SEAT" else 4
    if len(plist) != need:
        raise PrimitiveError(f"{subtype} 需要 {need} 名玩家，得到 {len(plist)}")
    if len(set(plist)) != len(plist):
        raise PrimitiveError(f"{subtype} 的玩家不得重复：{plist}")
    return primitive("TopologyMutation", subtype=subtype, players=plist,
                     recompute=("seat_mapping", "adjacency", "distance", "attack_range"), **extra)


def skill_mutation(subtype: str, target: str, skill_id: str, *,
                   source: str | None = None, duration: str | None = None, **extra: Any) -> dict[str, Any]:
    """技能集合变动。技能集合不得假设固定（§9.7）。"""
    if subtype not in SKILL_MUTATIONS:
        raise PrimitiveError(f"未知技能变动 {subtype!r}，合法值 {SKILL_MUTATIONS}")
    if duration is not None and duration not in DURATIONS:
        raise PrimitiveError(f"未知生命周期 {duration!r}，合法值 {DURATIONS}")
    if subtype in ("COPY", "TEMPORARY_GRANT", "ADD") and source is None:
        raise PrimitiveError(f"{subtype} 必须给出技能来源 source（§25 禁止推断来源）")
    return primitive("SkillMutation", subtype=subtype, target=target, skill_id=skill_id,
                     source=source, duration=duration, **extra)


def rule_modifier(rule_modifier_obj: Mapping[str, Any], **extra: Any) -> dict[str, Any]:
    return primitive("RuleModifier", rule_modifier=dict(rule_modifier_obj), **extra)


def transformation(
    *,
    physical_card: Mapping[str, Any],
    virtual_card: Mapping[str, Any],
    original_suit: str,
    original_rank: str,
    original_type: str,
    transformation_source: str,
    **extra: Any,
) -> dict[str, Any]:
    """手牌转化：一张实体牌可有多种用途，但六项原始信息必须保留（§9.9 / §12）。"""
    missing = [k for k, v in (
        ("physical_card", physical_card), ("virtual_card", virtual_card),
        ("original_suit", original_suit), ("original_rank", original_rank),
        ("original_type", original_type), ("transformation_source", transformation_source),
    ) if v is None or (isinstance(v, str) and not v.strip())]
    if missing:
        raise PrimitiveError(f"Transformation 缺少必需保留项 {missing}（§9.9）")
    return primitive("Transformation", physical_card=dict(physical_card),
                     virtual=dict(virtual_card), virtual_card=dict(virtual_card),
                     original_suit=original_suit, original_rank=original_rank,
                     original_type=original_type, transformation_source=transformation_source, **extra)


def ir_transformation(
    *,
    source_filter: Mapping[str, Any],
    virtual_card: Mapping[str, Any],
    transformation_source: str,
    usage: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """IR 阶段的『手牌转化』原语（§9.9 / §12 / §29-8）。

    解析期无法给出虚拟牌的花色与点数（运行时继承来源实体牌），也无法给出具体的
    physical_card，故显式标记 ``ir_relative=True``、``inherit_from_physical=True``，
    并把 original_suit/original_rank/original_type 记为 null —— 这是对『当前未知』的
    **显式表达，而不是默认值**（§25）。执行器必须在运行时把 IrVirtualCard 绑定为
    实体 VirtualCard 后方可结算，不得在解析期猜测花色与点数。
    """
    if not isinstance(source_filter, Mapping) or not source_filter:
        raise PrimitiveError("ir_transformation 必须给出非空 source_filter（禁止凭空猜测来源牌）")
    vc = dict(virtual_card)
    if not vc.get("virtual_name"):
        raise PrimitiveError("ir_transformation 的 virtual_card 必须给出 virtual_name")
    vc.setdefault("inherit_from_physical", True)
    if vc["inherit_from_physical"] is not True:
        raise PrimitiveError("IR 阶段 virtual_card 必须 inherit_from_physical=True（§25 禁止猜测花色点数）")
    value: dict[str, Any] = {
        "ir_relative": True,
        "physical_card": {"ir_relative": True, "filter": dict(source_filter)},
        "physical_filter": dict(source_filter),
        "virtual": vc,
        "virtual_card": dict(vc),
        "original_suit": None,
        "original_rank": None,
        "original_type": None,
        "transformation_source": transformation_source,
        "preserve": list(TRANSFORMATION_PRESERVED),
    }
    if usage is not None:
        value["usage"] = usage
    value.update(extra)
    return primitive("Transformation", **value)


def persistent_effect(subtype: str, duration: str, *, source_skill: str | None = None,
                      owner: str | None = None, **extra: Any) -> dict[str, Any]:
    """延时锦囊/持续状态/未来触发器。生命周期必须明确（§9.10 / §9.11）。"""
    if duration not in DURATIONS:
        raise PrimitiveError(f"未知生命周期 {duration!r}，合法值 {DURATIONS}")
    return primitive("PersistentEffect", subtype=subtype, duration=duration,
                     source_skill=source_skill, owner=owner, **extra)


def duration(d: str, **extra: Any) -> dict[str, Any]:
    if d not in DURATIONS:
        raise PrimitiveError(f"未知生命周期 {d!r}，合法值 {DURATIONS}")
    return primitive("Duration", duration=d, **extra)


def character_mutation(mutation_obj: Mapping[str, Any], **extra: Any) -> dict[str, Any]:
    return primitive("CharacterMutation", character_mutation=dict(mutation_obj), **extra)


# ------------------------------------------------------------------ 校验
def validate_primitive(p: Mapping[str, Any]) -> None:
    """结构校验。不合法即抛 PrimitiveError（§25 禁止静默继续）。"""
    if not isinstance(p, Mapping):
        raise PrimitiveError(f"原语必须是对象，得到 {type(p).__name__}")
    if "kind" not in p or "value" not in p:
        raise PrimitiveError("原语必须含 kind 与 value（§9）")
    kind = p["kind"]
    if kind not in PRIMITIVE_KINDS:
        raise PrimitiveError(f"未知原语类型 {kind!r}，合法值 {PRIMITIVE_KINDS}")
    value = p["value"]
    if not isinstance(value, Mapping):
        raise PrimitiveError(f"{kind}.value 必须是对象")

    for f in REQUIRED_FIELDS[kind]:
        if f in value and value[f] is not None:
            continue
        alts = FIELD_ALTERNATIVES.get(kind, {}).get(f, ())
        if any(isinstance(value.get(a), str) and value.get(a, "").strip() for a in alts):
            continue
        raise PrimitiveError(f"{kind} 缺少必需字段 {f!r}（§25 禁止填默认值）")

    if kind == "ResourceMutation":
        if value.get("resource") not in RESOURCE_TARGETS and value.get("subtype") not in RESOURCE_TARGETS:
            raise PrimitiveError(
                f"ResourceMutation 资源必须是 {RESOURCE_TARGETS} 之一，得到 "
                f"resource={value.get('resource')!r} subtype={value.get('subtype')!r}"
            )
        amt = value.get("amount")
        if amt is None:
            expr = value.get("amount_expr")
            if not (isinstance(expr, str) and expr.strip()):
                raise PrimitiveError("ResourceMutation 必须给出整数 amount 或非空 amount_expr（§25）")
        elif not isinstance(amt, int) or isinstance(amt, bool):
            raise PrimitiveError(f"ResourceMutation.amount 必须是整数，得到 {amt!r}")
    elif kind == "ZoneMutation":
        for name in ("zone_from", "zone_to"):
            z = value.get(name)
            if z is not None and z not in ZONES:
                raise PrimitiveError(f"ZoneMutation.{name}={z!r} 非法，合法值 {ZONES}")
        if value.get("zone_from") is None and value.get("zone_to") is None:
            raise PrimitiveError("ZoneMutation 的 zone_from 与 zone_to 不能同时为空")
    elif kind == "PhaseMutation":
        mv = value.get("movement") or value.get("subtype")
        try:
            _norm_phase_movement(mv)
        except PrimitiveError:
            raise
        if value.get("target") not in PHASES:
            raise PrimitiveError(f"PhaseMutation.target 必须是 {PHASES} 之一，得到 {value.get('target')!r}")
    elif kind == "SkillMutation":
        if value.get("subtype") not in SKILL_MUTATIONS:
            raise PrimitiveError(f"SkillMutation.subtype 必须是 {SKILL_MUTATIONS} 之一")
    elif kind == "TopologyMutation":
        if value.get("subtype") not in TOPOLOGY_MUTATIONS:
            raise PrimitiveError(f"TopologyMutation.subtype 必须是 {TOPOLOGY_MUTATIONS} 之一")
    elif kind in ("PersistentEffect", "Duration"):
        if value.get("duration") not in DURATIONS:
            raise PrimitiveError(f"{kind}.duration 必须是 {DURATIONS} 之一，得到 {value.get('duration')!r}")
    elif kind == "Transformation":
        missing = [k for k in TRANSFORMATION_PRESERVED
                   if k not in value and not (k == "virtual_card" and "virtual" in value)]
        if missing:
            raise PrimitiveError(f"Transformation 缺少保留项 {missing}（§9.9）")
        if "original_suit" not in value or "original_rank" not in value or "original_type" not in value:
            raise PrimitiveError("Transformation 必须显式给出 original_suit/original_rank/original_type（§9.9）")
    elif kind == "CharacterMutation":
        cm = value.get("character_mutation")
        if not isinstance(cm, Mapping):
            raise PrimitiveError("CharacterMutation.character_mutation 必须是对象")
        if cm.get("mutation_type") not in CHARACTER_MUTATION_TYPES:
            raise PrimitiveError(
                f"character_mutation.mutation_type 必须是 {CHARACTER_MUTATION_TYPES} 之一，"
                f"得到 {cm.get('mutation_type')!r}"
            )
    elif kind == "RuleModifier":
        rm = value.get("rule_modifier")
        if not isinstance(rm, Mapping) or not {"rule", "operation", "source"} <= set(rm):
            raise PrimitiveError("rule_modifier 必须含 rule / operation / source（§9.8）")


def validate_all(primitives: Iterable[Mapping[str, Any]]) -> int:
    """批量校验，返回通过数量；任一失败即抛错（用于数据管线 fail-fast）。"""
    n = 0
    for i, p in enumerate(primitives):
        try:
            validate_primitive(p)
        except PrimitiveError as exc:
            raise PrimitiveError(f"第 {i} 个原语非法：{exc}") from exc
        n += 1
    return n
