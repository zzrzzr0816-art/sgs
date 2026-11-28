# -*- coding: utf-8 -*-
"""primitives 模块自检：§9 十二类原语构造与校验。

直接运行：python 测试/test_primitives.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2 import primitives as P  # noqa: E402

CHECKS = 0


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def raises(fn, contains: str) -> None:
    global CHECKS
    CHECKS += 1
    try:
        fn()
    except P.PrimitiveError as exc:
        if contains and contains not in str(exc):
            raise AssertionError(f"异常信息不含 {contains!r}：{exc}")
        return
    raise AssertionError(f"预期 PrimitiveError（含 {contains!r}）但未抛出")


def main() -> int:
    # ---------- 十二类全部可构造 ----------
    seen: list[dict] = []
    seen.append(P.event("SLASH_USED", source="player_A"))
    seen.append(P.state_mutation("ALIVE_SET", target="player_B", alive=False))
    seen.append(P.resource_mutation("player_B", "HP", -1))
    seen.append(P.zone_mutation("player_A", zone_from="HAND", zone_to="DISCARD_PILE",
                                card_def_id="slash"))
    seen.append(P.phase_mutation("SKIP", "PLAY", scope="CURRENT_TURN"))
    seen.append(P.topology_mutation("SWAP_SEAT", ["player_A", "player_B"]))
    seen.append(P.skill_mutation("DISABLE", "player_B", "g001:仁德", duration="THIS_TURN"))
    seen.append(P.rule_modifier({"rule": "SLASH_DISTANCE_CHECK", "operation": "BYPASS",
                                 "source": "g001:仁德"}))
    seen.append(P.transformation(
        physical_card={"card_def_id": "slash", "suit": "SPADE", "rank": "7"},
        virtual_card={"virtual_name": "杀"}, original_suit="SPADE", original_rank="7",
        original_type="BASIC", transformation_source="g018:咆哮"))
    seen.append(P.persistent_effect("DELAYED_TRICK", "UNTIL_NEXT_TURN", source_skill="trick_lebu"))
    seen.append(P.duration("THIS_TURN"))
    seen.append(P.character_mutation({"mutation_id": "m1", "mutation_type": "TRANSFORM_GENERAL",
                                      "target": "player_B", "preserve": {"hp": True},
                                      "replace": {"skills": True}}))
    check(len(seen) == 12, "应能构造十二类原语")
    check({p["kind"] for p in seen} == set(P.PRIMITIVE_KINDS), "十二类齐备")
    check(P.validate_all(seen) == 12, "批量校验通过 12 条")

    # ---------- 阶段变动别名与规范化 ----------
    pm = P.phase_mutation("SKIP", "PLAY")
    check(pm["value"]["subtype"] == "SKIP_PHASE", "SKIP 应规范化为 SKIP_PHASE")
    check(P.phase_mutation("END_EARLY", "DISCARD")["value"]["movement"] == "END_PHASE_EARLY",
          "END_EARLY 应规范化为 END_PHASE_EARLY")

    # ---------- 资源枚举 ----------
    check(P.resource_mutation("player_A", "ARMOR", 1)["value"]["resource"] == "ARMOR", "ARMOR 合法")
    check(P.resource_mutation("player_A", "MARK", -2)["value"]["amount"] == -2, "允许负值")
    raises(lambda: P.resource_mutation("player_A", "GOLD", 1), "未知资源")
    raises(lambda: P.resource_mutation("player_A", "HP", 1.5), "必须是整数")

    # ---------- 区域枚举 ----------
    raises(lambda: P.zone_mutation("player_A", zone_from="HAND", zone_to="VOID"), "非法")
    raises(lambda: P.zone_mutation("player_A", zone_from=None, zone_to=None), "不能同时为空")
    raises(lambda: P.zone_mutation("player_A", zone_from="HAND", zone_to="TABLE"), "必须指明具体牌")
    check(P.zone_mutation("player_A", zone_from="DRAW_PILE", zone_to="HAND", count=2)["value"]["count"] == 2,
          "按数量移动合法")
    # subtype 可选：未给出时**不得**写入 subtype=None（Schema 要求非 null，§24 第一道）
    draw = P.zone_mutation("player_A", zone_from="DRAW_PILE", zone_to="HAND", count=2)
    check("subtype" not in draw["value"], "未指定 subtype 时不得写入 subtype=None")
    check(P.zone_mutation("player_A", zone_from="HAND", zone_to="DISCARD_PILE", count=1,
                          subtype="DISCARD")["value"]["subtype"] == "DISCARD",
          "显式 subtype 应保留")

    # ---------- 阶段枚举 ----------
    raises(lambda: P.phase_mutation("SKIP", "COMBAT"), "未知阶段")
    raises(lambda: P.phase_mutation("PAUSE", "PLAY"), "未知阶段变动")

    # ---------- 拓扑 ----------
    tm = P.topology_mutation("SWAP_SEAT", ["player_A", "player_C"])
    check(tm["value"]["recompute"] == ("seat_mapping", "adjacency", "distance", "attack_range"),
          "换座后必须重算四项（§9.6）")
    raises(lambda: P.topology_mutation("SWAP_SEAT", ["player_A"]), "需要 2 名玩家")
    raises(lambda: P.topology_mutation("SWAP_SEAT", ["player_A", "player_A"]), "不得重复")
    raises(lambda: P.topology_mutation("ROTATE", ["player_A", "player_B"]), "未知拓扑变动")

    # ---------- 技能变动 ----------
    raises(lambda: P.skill_mutation("DELETE", "player_A", "g001:仁德"), "未知技能变动")
    raises(lambda: P.skill_mutation("COPY", "player_A", "g001:仁德"), "必须给出技能来源")
    raises(lambda: P.skill_mutation("TEMPORARY_GRANT", "player_A", "g001:仁德", source="x",
                                    duration="FOREVER"), "未知生命周期")

    # ---------- 转化必须保留六项 ----------
    raises(lambda: P.transformation(physical_card={"card_def_id": "slash"},
                                    virtual_card={"virtual_name": "杀"},
                                    original_suit="SPADE", original_rank="7",
                                    original_type="", transformation_source="g018:咆哮"),
           "缺少必需保留项")
    tr = P.transformation(physical_card={"card_def_id": "slash"}, virtual_card={"virtual_name": "杀"},
                          original_suit="SPADE", original_rank="7", original_type="BASIC",
                          transformation_source="g018:咆哮")
    for k in P.TRANSFORMATION_PRESERVED:
        check(k in tr["value"], f"转化须保留 {k}")

    # ---------- IR 期手牌转化（§9.9 / §12 / §29-8；§25 显式未知而非默认值） ----------
    irt = P.ir_transformation(
        source_filter={"min_count": 1, "max_count": 1, "colors": ["RED"]},
        virtual_card={"virtual_name": "杀", "card_def_id": "slash"},
        transformation_source="g900:武圣", usage="EITHER_USE_OR_PLAY")
    check(irt["kind"] == "Transformation", "IR 转化应为 Transformation 原语")
    for k in P.TRANSFORMATION_PRESERVED:
        check(k in irt["value"], f"IR 转化须保留 {k}")
    check(irt["value"]["ir_relative"] is True, "IR 转化须显式 ir_relative=True（未绑定实体牌）")
    check(irt["value"]["virtual"]["inherit_from_physical"] is True,
          "IR 虚拟牌须 inherit_from_physical=True")
    check(irt["value"]["original_suit"] is None and irt["value"]["original_rank"] is None
          and irt["value"]["original_type"] is None,
          "IR 转化花色/点数/类型须为 null（§25 禁止填默认值）")
    check(irt["value"]["usage"] == "EITHER_USE_OR_PLAY", "usage 应透传")
    raises(lambda: P.ir_transformation(source_filter={}, virtual_card={"virtual_name": "杀"},
                                       transformation_source="g900:武圣"), "非空 source_filter")
    raises(lambda: P.ir_transformation(source_filter={"colors": ["RED"]}, virtual_card={},
                                       transformation_source="g900:武圣"), "virtual_name")
    raises(lambda: P.ir_transformation(source_filter={"colors": ["RED"]},
                                       virtual_card={"virtual_name": "杀", "inherit_from_physical": False},
                                       transformation_source="g900:武圣"), "inherit_from_physical=True")

    # ---------- 生命周期 ----------
    check(P.duration("CUSTOM_CONDITION")["value"]["duration"] == "CUSTOM_CONDITION", "自定义条件合法")
    raises(lambda: P.duration("FOREVER"), "未知生命周期")
    raises(lambda: P.persistent_effect("DELAYED_TRICK", "WHILE_ALIVE"), "未知生命周期")

    # ---------- 武将替换 ----------
    raises(lambda: P.character_mutation({"mutation_id": "m", "mutation_type": "SWAP", "target": "player_A",
                                         "preserve": {}, "replace": {}}), "mutation_type 必须是")

    # ---------- 通用校验 ----------
    raises(lambda: P.primitive("Unknown", subtype="x"), "未知原语类型")
    raises(lambda: P.primitive("Event"), "缺少必需字段")
    raises(lambda: P.validate_primitive({"kind": "Event"}), "必须含 kind 与 value")
    raises(lambda: P.validate_all([P.duration("THIS_TURN"), {"kind": "Duration", "value": {}}]), "第 1 个原语非法")

    print(f"primitives checks passed: {CHECKS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
