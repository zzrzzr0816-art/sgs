# -*- coding: utf-8 -*-
"""coords 模块自检：三坐标系、座次交换、距离重算、攻击范围与坐骑加成。

直接运行：python 测试/test_coords.py
对应开发文档 §4、§9.6、§29（调换座次 / 距离重算 / 攻击范围）。
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2.coords import (  # noqa: E402
    CoordinateError,
    PLAYER_IDS,
    Topology,
    attack_range_of,
    can_reach,
    effective_distance,
    horse_bonus,
)
from sgs2v2.registry import Registry  # noqa: E402

CHECKS = 0


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def raises(fn, msg_contains: str) -> None:
    global CHECKS
    CHECKS += 1
    try:
        fn()
    except CoordinateError as exc:
        if msg_contains and msg_contains not in str(exc):
            raise AssertionError(f"异常信息不含 {msg_contains!r}：{exc}")
        return
    raise AssertionError(f"预期 CoordinateError（含 {msg_contains!r}）但未抛出")


def main() -> int:
    reg = Registry()
    topo = Topology.initial()

    # ---------- §4.1/4.2 Player 与 Seat ----------
    check(topo.seat_of("player_A") == "P1", "player_A 应在 P1")
    check(topo.seat_of("player_D") == "P4", "player_D 应在 P4")
    check(topo.player_at("P2") == "player_B", "P2 应为 player_B")
    check(len(PLAYER_IDS) == 4, "共四名玩家")

    # ---------- §4.3 Relation 由视角计算 ----------
    check(topo.relation("player_A", "player_A") == "SELF", "自己应为 SELF")
    check(topo.relation("player_A", "player_D") == "ALLY", "A(1号) 与 D(4号) 应为队友")
    check(topo.relation("player_A", "player_B") == "ENEMY", "A(1号) 与 B(2号) 应为敌人")
    check(topo.relation("player_C", "player_A") == "ENEMY", "从 C 视角 A 应为敌人")

    # ---------- §9.6 基础座位距离 ----------
    alive4 = list(PLAYER_IDS)
    d = topo.seat_distance(alive4)
    check(d["player_A"]["player_B"] == 1, "相邻距离应为 1")
    check(d["player_A"]["player_D"] == 1, "A 与 D 相邻距离应为 1")
    check(d["player_A"]["player_C"] == 2, "对位距离应为 2")
    check(d["player_B"]["player_D"] == 2, "B 与 D 对位距离应为 2")
    check({frozenset(p) for p in topo.adjacency(alive4)} == {
        frozenset(("player_A", "player_B")), frozenset(("player_A", "player_D")),
        frozenset(("player_B", "player_C")), frozenset(("player_C", "player_D"))},
        "相邻对应为四组")

    # ---------- §9.6 TopologyMutation：交换座次后重算 ----------
    swapped = topo.swapped("player_A", "player_B")
    check(swapped.seat_of("player_A") == "P2", "交换后 A 应在 P2")
    check(swapped.seat_of("player_B") == "P1", "交换后 B 应在 P1")
    check(swapped.relation("player_A", "player_B") == "ENEMY", "换座后队伍关系不变，仍为敌人")
    check(swapped.relation("player_A", "player_D") == "ALLY", "换座后 A 与 D 仍为队友")
    check(swapped.seat_of("player_C") == "P3", "未参与交换的 C 不变")
    ds = swapped.seat_distance(alive4)
    check(ds["player_A"]["player_B"] == 1, "换座后 A(P2) 与 B(P1) 相邻")
    check(ds["player_A"]["player_C"] == 1, "换座后 A(P2) 与 C(P3) 相邻")
    check(ds["player_A"]["player_D"] == 2, "换座后 A(P2) 与 D(P4) 变为对位，距离 2（原为 1）")
    check(topo.seat_of("player_A") == "P1", "原拓扑不可变，A 仍应在 P1")
    check(topo.seat_distance(alive4)["player_A"]["player_D"] == 1, "原拓扑 A 与 D 距离仍为 1")

    # ---------- 阵亡者不参与距离计数 ----------
    d3 = topo.seat_distance(["player_A", "player_B", "player_C"])
    check(d3["player_A"]["player_C"] == 1, "D 阵亡后 A 与 C 相邻，距离应为 1")
    check(d3["player_A"]["player_B"] == 1, "A 与 B 相邻")
    check(topo.adjacency(["player_A", "player_B"]) == [("player_A", "player_B")],
          "仅两人存活时相邻对为一")

    # ---------- 攻击范围与坐骑 ----------
    bare = {"equipment": []}
    check(attack_range_of(bare, reg) == 1, "无武器攻击范围应为 1")
    check(horse_bonus(bare, reg) == (0, 0), "无坐骑加成为 0")

    qinglong = {"equipment": [{"card_def_id": "weapon_qinglong_yanyuedao"}]}
    expect = reg.require_card("weapon_qinglong_yanyuedao")["attack_range"]
    check(attack_range_of(qinglong, reg) == expect, f"青龙偃月刀范围应为 {expect}")
    check(attack_range_of(qinglong, reg) >= 3, "青龙偃月刀范围应不小于 3")

    # 目标防御马：距离 +1
    defender = {"equipment": [{"card_def_id": "horse_def_huailiu"}]}
    players = {"player_A": bare, "player_B": defender, "player_C": bare, "player_D": bare}
    base = topo.seat_distance(alive4)["player_A"]["player_B"]
    check(effective_distance(topo, alive4, "player_A", "player_B", players, reg) == base + 1,
          "目标有 +1 马时距离应 +1")

    # 自己进攻马：距离 −1（但下限 1）
    attacker = {"equipment": [{"card_def_id": "horse_off_chitu"}]}
    players2 = {"player_A": attacker, "player_B": bare, "player_C": bare, "player_D": bare}
    check(effective_distance(topo, alive4, "player_A", "player_C", players2, reg) == 1,
          "对位 2 距离 −1 后应为 1（下限 1）")

    # 攻击范围判定
    players3 = {"player_A": qinglong, "player_B": bare, "player_C": bare, "player_D": bare}
    check(can_reach(topo, alive4, "player_A", "player_C", players3, reg) is True,
          "范围 3 应够到对位（距离 2）")
    check(can_reach(topo, alive4, "player_A", "player_C", {"player_A": bare, **{k: bare for k in PLAYER_IDS if k != "player_A"}}, reg) is False,
          "无武器（范围 1）应够不到对位（距离 2）")

    # ---------- 禁止静默默认：未知牌必须报错 ----------
    raises(lambda: attack_range_of({"equipment": [{"card_def_id": "no_such"}]}, reg), "未在牌库定义")
    raises(lambda: horse_bonus({"equipment": [{"card_def_id": "no_such"}]}, reg), "未在牌库定义")
    raises(lambda: attack_range_of({"equipment": [{"card_def_id": "weapon_qinglong_yanyuedao"}]}, None),
           "未提供")
    raises(lambda: topo.seat_of("player_Z"), "未知 player_id")
    raises(lambda: Topology.initial({"player_A": "T1", "player_B": "T1", "player_C": "T2", "player_D": "T2"}),
           "非法队伍")
    raises(lambda: effective_distance(topo, ["player_A", "player_B"], "player_A", "player_D",
                                      {"player_A": bare, "player_B": bare}, reg), "不存在距离")

    print(f"coords checks passed: {CHECKS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
