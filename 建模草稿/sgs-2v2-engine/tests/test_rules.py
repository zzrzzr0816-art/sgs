# -*- coding: utf-8 -*-
"""rules 模块自检：§14 合法动作生成与校验、§14.1 一等拒绝动作。

覆盖开发文档 §14 / §14.1 / §24 / §25 / §29：
    普通杀→闪 / 主动技能选择不发动 / 出牌阶段限一次 / 本回合额外次数 /
    群体锦囊多目标 / 距离与攻击范围 / 装备限制 / 拒绝项恒存在。

直接运行：python 测试/test_rules.py
"""
from __future__ import annotations

import copy
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2 import rules as R  # noqa: E402
from sgs2v2.coords import Topology  # noqa: E402
from sgs2v2.registry import Registry  # noqa: E402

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
    except R.RuleError as exc:
        if contains and contains not in str(exc):
            raise AssertionError(f"异常信息不含 {contains!r}：{exc}")
        return
    raise AssertionError(f"预期 RuleError（含 {contains!r}）但未抛出")


def mk_player(alive: bool = True, hp: int = 4, max_hp: int = 4, hand_count: int = 4,
              equipment: tuple[str, ...] = (), judgement_zone: tuple[str, ...] = ()) -> dict:
    return {
        "alive": alive, "hp": hp, "hand_count": hand_count,
        "character": {"max_hp": max_hp},
        "equipment": [{"card_def_id": c} for c in equipment],
        "judgement_zone": list(judgement_zone),
    }


def hand(*cids: str) -> list[dict]:
    return [{"card_def_id": c, "suit": "SPADE", "rank": str(7 + i)} for i, c in enumerate(cids)]


def players_default(**over) -> dict[str, dict]:
    base = {p: mk_player() for p in ("player_A", "player_B", "player_C", "player_D")}
    base.update(over)
    return base


def uses(actions: list[dict], cid: str) -> list[dict]:
    return [a for a in actions if a["type"] == "USE_CARD"
            and a.get("card", {}).get("card_def_id") == cid]


def types_of(actions: list[dict]) -> set[str]:
    return {a["type"] for a in actions}


def ctx_for(reg, actor="player_A", cards=("slash",), players=None, **kw) -> R.PlayContext:
    return R.PlayContext(actor=actor, players=players or players_default(),
                         topology=Topology.initial(), registry=reg, hand=hand(*cards), **kw)


def main() -> int:
    reg = Registry()

    # ================= A. 规则表构建与 evidence 断言（§24） =================
    specs = R.build_rule_specs(reg)
    check(len(specs) == 43, f"规则表应覆盖 43 张牌，实际 {len(specs)}")
    check(sum(1 for s in specs.values() if s.template == R.T_EQUIP) == 22, "装备牌应为 22 张")
    sl = specs["slash"]
    check(sl.template == R.T_SINGLE_OTHER, "【杀】应为单目标")
    check(sl.distance == R.DIST_ATTACK_RANGE, "【杀】距离应为攻击范围")
    check(sl.play_per_turn == 1, "【杀】每回合限一次")
    check(specs["dodge"].response_only, "【闪】应为响应牌")
    check(specs["trick_wuxie"].response_only, "【无懈可击】应为响应牌")
    check(specs["trick_nanman"].group and specs["trick_nanman"].template == R.T_ALL_OTHERS,
          "【南蛮入侵】应为除你外群体的群体牌")
    check(specs["trick_taoyuan"].template == R.T_ALL, "【桃园结义】目标应为全体")
    check(specs["trick_shunshou"].distance == R.DIST_LE_1, "【顺手牵羊】距离应为 1 以内")
    check(specs["trick_guohe"].distance == R.DIST_UNLIMITED, "【过河拆桥】应无距离限制")
    check(specs["trick_tiesuo"].recast, "【铁索连环】应可重铸")
    check(specs["trick_bingliang"].delayed, "【兵粮寸断】应为延时锦囊")
    check(all(s.evidence for s in specs.values()), "每条规则都应带 evidence 原文佐证")
    check(len(R.KNOWN_OPEN_QUESTIONS) == 3, "开放问题应显式记录")

    # evidence 断言生效：篡改 official_text 后必须抛错（禁止静默猜测）
    fake = copy.deepcopy(reg.cards)
    for c in fake:
        if c["card_def_id"] == "slash":
            c["official_text"] = "（被篡改，缺少原文佐证）"
    raises(lambda: R.build_rule_specs(types.SimpleNamespace(cards=fake)),
           "无法从 official_text")

    # 未归类牌必须报错：把某张牌类型改掉且不在 CURATED_SPECS 中
    fake2 = copy.deepcopy(reg.cards)
    for c in fake2:
        if c["card_def_id"] == "armor_bagua":
            c["card_type"] = "UNKNOWN_TYPE"
    raises(lambda: R.build_rule_specs(types.SimpleNamespace(cards=fake2)),
           "无法从 official_text")

    # ================= B. 出牌阶段基础生成（§14） =================
    c1 = ctx_for(reg, cards=("slash", "dodge", "peach", "weapon_qinglong_yanyuedao"))
    acts = R.generate_play_phase_actions(c1)
    check(types_of(acts) >= {"USE_CARD", "EQUIP", "END_PHASE"}, "应含使用/装备/结束阶段")
    slash_acts = uses(acts, "slash")
    check(sorted(tuple(a["targets"]) for a in slash_acts) ==
          [("player_B",), ("player_D",)], f"攻击范围 1 应只够到相邻的 B、D：{slash_acts}")
    check(not uses(acts, "dodge"), "【闪】不可主动使用")
    check(not uses(acts, "peach"), "无人受伤时【桃】无可选目标")
    check(len([a for a in acts if a["type"] == "EQUIP"]) == 1, "武器应生成装备动作")
    check(acts[-1]["type"] == "END_PHASE", "END_PHASE 必须恒存在且最后（§14.1）")
    check(R.is_decline(acts[-1]), "END_PHASE 属一等拒绝动作")

    # 【酒】对自己使用，targets 为空
    c2 = ctx_for(reg, cards=("wine",))
    a2 = uses(R.generate_play_phase_actions(c2), "wine")
    check(len(a2) == 1 and a2[0]["targets"] == [], "【酒】应对自己使用（targets 为空）")

    # ================= C. 出牌阶段限一次 / 本回合额外次数（§29） =================
    check(not uses(R.generate_play_phase_actions(ctx_for(reg, cards=("slash",), slash_used=1)),
                   "slash"), "本回合【杀】已用一次后不应再生成")
    lunu = ctx_for(reg, cards=("slash",), slash_used=1,
                   players=players_default(player_A=mk_player(equipment=("weapon_zhuge_lianu",))))
    check(uses(R.generate_play_phase_actions(lunu), "slash"),
          "诸葛连弩『无次数限制』应解除每回合一次限制")
    check(not uses(R.generate_play_phase_actions(ctx_for(reg, cards=("wine",), wine_used=1)),
                   "wine"), "【酒】出牌阶段限一次")

    # ================= D. 距离与武器攻击范围 =================
    bow = ctx_for(reg, cards=("slash",), players=players_default(
        player_A=mk_player(equipment=("weapon_qilin_bow",))))  # 麒麟弓 攻击范围 5
    check("player_C" in {a["targets"][0] for a in uses(R.generate_play_phase_actions(bow), "slash")},
          "麒麟弓（范围 5）应能打到对位的 C")
    # SLASH_DISTANCE_CHECK BYPASS 规则修正
    bypass = ctx_for(reg, cards=("slash",),
                     rule_modifiers=({"rule": "SLASH_DISTANCE_CHECK", "operation": "BYPASS",
                                      "target": "player_A"},))
    check("player_C" in {a["targets"][0] for a in uses(R.generate_play_phase_actions(bypass), "slash")},
          "距离豁免规则修正后应能打到 C")
    # CANNOT_BE_SLASH_TARGET
    cant = ctx_for(reg, cards=("slash",),
                   rule_modifiers=({"rule": "CANNOT_BE_SLASH_TARGET", "target": "player_B"},))
    tgts = sorted(a["targets"][0] for a in uses(R.generate_play_phase_actions(cant), "slash"))
    check(tgts == ["player_D"], f"被修正者不可成为【杀】目标：{tgts}")

    # ================= E. 群体锦囊多目标 =================
    for cid, expect in (("trick_nanman", ["player_B", "player_C", "player_D"]),
                        ("trick_wanjian", ["player_B", "player_C", "player_D"]),
                        ("trick_taoyuan", ["player_A", "player_B", "player_C", "player_D"]),
                        ("trick_wugu", ["player_A", "player_B", "player_C", "player_D"])):
        g = uses(R.generate_play_phase_actions(ctx_for(reg, cards=(cid,))), cid)
        check(len(g) == 1, f"{cid} 应只生成一次群体动作，实际 {len(g)}")
        check(sorted(g[0]["targets"]) == expect, f"{cid} 目标应为 {expect}，实际 {g[0]['targets']}")

    # ================= F. 铁索连环：单/双目标 + 重铸 =================
    ts = R.generate_play_phase_actions(ctx_for(reg, cards=("trick_tiesuo",)))
    ts_uses = uses(ts, "trick_tiesuo")
    check(len(ts_uses) == 6, f"铁索应为 3 单目标 + 3 双目标，实际 {len(ts_uses)}")
    check(sum(1 for a in ts_uses if len(a["targets"]) == 2) == 3, "铁索应有 3 个双目标组合")
    check(any(a["type"] == "RECAST_CARD" for a in ts), "铁索应生成重铸动作")

    # ================= G. 借刀杀人：持武器者 A × A 攻击范围内的 B =================
    jd_players = players_default(player_B=mk_player(equipment=("weapon_qinglong_yanyuedao",)))
    jd = uses(R.generate_play_phase_actions(ctx_for(reg, cards=("trick_jiedao",), players=jd_players)),
              "trick_jiedao")
    check(all(a["targets"][0] == "player_B" for a in jd), "借刀杀人的 A 应为持武器的 player_B")
    check(len(jd) == 2, f"B 应能在范围内指定 C、D 两名角色，实际 {len(jd)}")
    no_w = uses(R.generate_play_phase_actions(ctx_for(reg, cards=("trick_jiedao",))), "trick_jiedao")
    check(not no_w, "场上无武器时不应生成借刀杀人")

    # ================= H. 区域有牌 / 距离限定（过河拆桥、顺手牵羊） =================
    empty_c = players_default(player_C=mk_player(hand_count=0))
    gh = uses(R.generate_play_phase_actions(ctx_for(reg, cards=("trick_guohe",), players=empty_c)),
              "trick_guohe")
    check(sorted(a["targets"][0] for a in gh) == ["player_B", "player_D"],
          f"过河拆桥应排除区域内无牌的 C：{gh}")
    ss = uses(R.generate_play_phase_actions(ctx_for(reg, cards=("trick_shunshou",))), "trick_shunshou")
    check(sorted(a["targets"][0] for a in ss) == ["player_B", "player_D"],
          f"顺手牵羊限定距离 1 以内，应排除 C：{ss}")

    # ================= I. 方天画戟多目标（杀为最后手牌） =================
    ft = ctx_for(reg, cards=("slash",),
                 players=players_default(player_A=mk_player(equipment=("weapon_fangtian_huaji",))))
    ft_multi = [a for a in uses(R.generate_play_phase_actions(ft), "slash") if len(a["targets"]) > 1]
    check(any(sorted(a["targets"]) == ["player_B", "player_C", "player_D"] for a in ft_multi),
          "方天画戟且杀为最后手牌应能一次指定至多三个目标")
    ft2 = ctx_for(reg, cards=("slash", "peach"),
                  players=players_default(player_A=mk_player(equipment=("weapon_fangtian_huaji",))))
    check(not [a for a in uses(R.generate_play_phase_actions(ft2), "slash") if len(a["targets"]) > 1],
          "杀非最后手牌时不应有多目标")

    # ================= J. 可选技能：ACTIVATE_SKILL 与 DECLINE_SKILL 成对（§14.1） =================
    sk = R.generate_play_phase_actions(ctx_for(reg, cards=("slash",), optional_skills=("g001:仁德",)))
    check({"ACTIVATE_SKILL", "DECLINE_SKILL"} <= types_of(sk), "可选技能必须同时给出不发动")

    # ================= K. 响应窗口（§14.1） =================
    rd = R.generate_response_actions("player_B", hand("dodge", "slash", "peach"),
                                     "RESPONSE_DODGE", 3, registry=reg)
    check([a["card"]["card_def_id"] for a in rd if a["type"] == "RESPOND_CARD"] == ["dodge"],
          "RESPONSE_DODGE 只允许【闪】")
    check("RESPOND_NO_CARD" in types_of(rd), "RESPONSE_DODGE 必须含『不出闪』")
    rn = R.generate_response_actions("player_B", hand("trick_wuxie", "dodge"),
                                     "RESPONSE_NULLIFY", 4, registry=reg)
    check([a["card"]["card_def_id"] for a in rn if a["type"] == "RESPOND_CARD"] == ["trick_wuxie"],
          "RESPONSE_NULLIFY 只允许【无懈可击】")
    check(rn[-1]["type"] == "PASS", "RESPONSE_NULLIFY 必须含 PASS")
    raises(lambda: R.generate_response_actions("player_B", [], "UNKNOWN_WINDOW", 1, registry=reg),
           "未知响应窗口")

    # ================= L. make_window / assert_decline_present（§14.1 / §30） =================
    win = R.make_window("player_A", "PLAY_PHASE_ACTION", 12, "PLAY", acts)
    check(set(win) == {"decision_owner", "window_type", "current_event", "current_phase",
                       "response_to", "legal_actions", "active_modifiers", "deadline"},
          "DecisionWindow 必须为 §7.1 的八个字段")
    raises(lambda: R.make_window("player_A", "PLAY_PHASE_ACTION", 1, "PLAY", []),
           "没有任何合法动作")
    raises(lambda: R.make_window("player_B", "RESPONSE_DODGE", 3, "PLAY",
                                 [{"type": "RESPOND_CARD", "actor": "player_B"}]),
           "缺少一等拒绝动作")
    raises(lambda: R.make_window("player_A", "OPTIONAL_SKILL_TRIGGER", 1, "PLAY",
                                 [{"type": "ACTIVATE_SKILL", "actor": "player_A", "skill_id": "x"}]),
           "缺少一等拒绝动作")
    R.assert_decline_present("RESPONSE_PEACH_DYING",
                             [{"type": "DECLINE_RESCUE"}, {"type": "RESPOND_CARD"}])

    # ================= M. check_action 执行前复核 =================
    ck = ctx_for(reg, cards=("slash", "peach", "weapon_qinglong_yanyuedao"))
    R.check_action({"type": "USE_CARD", "actor": "player_A",
                    "card": {"card_def_id": "slash"}, "targets": ["player_B"]}, ck)
    R.check_action({"type": "END_PHASE", "actor": "player_A"}, ck)
    R.check_action({"type": "PASS", "actor": "player_A"}, ck)
    R.check_action({"type": "EQUIP", "actor": "player_A",
                    "card": {"card_def_id": "weapon_qinglong_yanyuedao"}}, ck)
    raises(lambda: R.check_action({"type": "USE_CARD", "actor": "player_A",
                                   "card": {"card_def_id": "slash"}, "targets": ["player_C"]}, ck),
           "攻击范围")
    raises(lambda: R.check_action({"type": "END_PHASE", "actor": "player_B"}, ck), "不符")
    raises(lambda: R.check_action({"type": "CHOOSE_TARGET", "actor": "player_A"}, ck), "未实现")
    raises(lambda: R.check_action({"type": "RECAST_CARD", "actor": "player_A",
                                   "card": {"card_def_id": "peach"}}, ck), "重铸")
    raises(lambda: R.check_action({"type": "USE_CARD", "actor": "player_A",
                                   "card": {"card_def_id": "dodge"}, "targets": []}, ck),
           "不可主动使用")
    raises(lambda: R.check_action({"type": "EQUIP", "actor": "player_A",
                                   "card": {"card_def_id": "peach"}}, ck), "不是装备牌")
    raises(lambda: R.check_action({"type": "ACTIVATE_SKILL", "actor": "player_A",
                                   "skill_id": "g001:仁德"}, ck), "不在当前可选技能")
    raises(lambda: R.check_action({"type": "UNKNOWN", "actor": "player_A"}, ck), "未知动作类型")

    ck_used = ctx_for(reg, cards=("slash",), slash_used=1)
    raises(lambda: R.check_action({"type": "USE_CARD", "actor": "player_A",
                                   "card": {"card_def_id": "slash"}, "targets": ["player_B"]}, ck_used),
           "已用尽")
    ck_cant = ctx_for(reg, cards=("slash",),
                      rule_modifiers=({"rule": "CANNOT_BE_SLASH_TARGET", "target": "player_B"},))
    raises(lambda: R.check_action({"type": "USE_CARD", "actor": "player_A",
                                   "card": {"card_def_id": "slash"}, "targets": ["player_B"]}, ck_cant),
           "不能成为")
    ck_skill = ctx_for(reg, cards=("slash",), optional_skills=("g001:仁德",))
    R.check_action({"type": "ACTIVATE_SKILL", "actor": "player_A", "skill_id": "g001:仁德"}, ck_skill)

    print(f"rules checks passed: {CHECKS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
