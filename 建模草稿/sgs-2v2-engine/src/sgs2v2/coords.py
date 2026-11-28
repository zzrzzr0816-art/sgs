# -*- coding: utf-8 -*-
"""§4 牌局统一坐标系 与 §9.6 TopologyMutation 距离重算。

三坐标系（必须同时存在，禁止互相绑定）：
    Player ID   player_A..player_D  一局内固定，不因换座/变身/获得技能而改变
    Seat ID     P1..P4              桌面当前座次，可被 TopologyMutation 改写
    Relation    SELF/ALLY/ENEMY     由当前决策者视角即时计算，绝不与座位绑定

2v2 队伍事实（手册 §2v2 队友推荐方法，逐字依据）：
    「队伍为1号＋4号、2号＋3号；四个座位分别独立决策，仅队友选将可见，敌方选将不进入己方选将信息。同一对局不允许同将。」

距离模型（手册『距离』标签：分别计算杀的攻击范围与其他牌的使用距离）：
    本模块实现标准圆形相对距离：只对存活玩家计数，取顺时针/逆时针两方向的最小步数。
    攻击范围与坐骑加成的最终判定在 §14 规则层，本模块只提供可重算的原始量。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

PLAYER_IDS: tuple[str, ...] = ("player_A", "player_B", "player_C", "player_D")
SEAT_IDS: tuple[str, ...] = ("P1", "P2", "P3", "P4")
RELATIONS: tuple[str, ...] = ("SELF", "ALLY", "ENEMY")
TEAMS: tuple[str, ...] = ("TEAM_A", "TEAM_B")

# 默认初始座次：player_A→P1 … player_D→P4；队伍为 1+4 号 vs 2+3 号。
DEFAULT_SEAT_ORDER: tuple[str, ...] = PLAYER_IDS
DEFAULT_TEAM_MAP: Mapping[str, str] = {
    "player_A": "TEAM_A",  # P1
    "player_B": "TEAM_B",  # P2
    "player_C": "TEAM_B",  # P3
    "player_D": "TEAM_A",  # P4
}

DISTANCE_NOTE = (
    "2v2 队友之间是否豁免距离需按官方 2v2 规则核验；当前按标准圆形距离（仅存活者计数）计算，"
    "未做队友豁免。"
)


class CoordinateError(RuntimeError):
    """坐标系/拓扑阶段的致命错误。对应 §25『必须停止』，禁止猜默认值继续跑。"""


# --------------------------------------------------------------------- 拓扑
@dataclass(frozen=True)
class Topology:
    """座次拓扑。不可变；任何座次变化都产生新对象（§9.6）。"""

    seat_order: tuple[str, str, str, str]
    team_map: Mapping[str, str]
    teammate_distance_exempt: bool = False
    notes: tuple[str, ...] = ()

    # ---------------------------------------------------------- construction
    @classmethod
    def initial(
        cls,
        team_map: Mapping[str, str] | None = None,
        teammate_distance_exempt: bool = False,
    ) -> "Topology":
        tm = dict(DEFAULT_TEAM_MAP if team_map is None else team_map)
        _check_team_map(tm)
        return cls(
            seat_order=tuple(DEFAULT_SEAT_ORDER),  # type: ignore[arg-type]
            team_map=tm,
            teammate_distance_exempt=teammate_distance_exempt,
            notes=(DISTANCE_NOTE,),
        )

    def __post_init__(self) -> None:
        if len(self.seat_order) != 4 or set(self.seat_order) != set(PLAYER_IDS):
            raise CoordinateError(f"seat_order 必须是 {PLAYER_IDS} 的一个排列，得到 {self.seat_order}")
        _check_team_map(dict(self.team_map))

    # ------------------------------------------------------------- seat/player
    def seat_of(self, player_id: str) -> str:
        self._require_player(player_id)
        return SEAT_IDS[self.seat_order.index(player_id)]

    def player_at(self, seat_id: str) -> str:
        if seat_id not in SEAT_IDS:
            raise CoordinateError(f"未知 seat_id={seat_id!r}，合法值 {SEAT_IDS}")
        return self.seat_order[SEAT_IDS.index(seat_id)]

    def _require_player(self, player_id: str) -> None:
        if player_id not in self.seat_order:
            raise CoordinateError(f"未知 player_id={player_id!r}，合法值 {self.seat_order}")

    # ---------------------------------------------------------------- relation
    def relation(self, viewer: str, other: str) -> str:
        """从 viewer 视角计算 other 的关系。禁止与座位绑定（§4.3）。"""
        self._require_player(viewer)
        self._require_player(other)
        if viewer == other:
            return "SELF"
        return "ALLY" if self.team_map[viewer] == self.team_map[other] else "ENEMY"

    def relation_map(self, viewer: str, players: Iterable[str] | None = None) -> dict[str, str]:
        targets = list(self.seat_order if players is None else players)
        return {p: self.relation(viewer, p) for p in targets}

    # ------------------------------------------------------------ mutation
    def swapped(self, a: str, b: str) -> "Topology":
        """TopologyMutation：交换两名玩家的座位，Player ID 不变（§4.2 / §9.6）。"""
        self._require_player(a)
        self._require_player(b)
        order = list(self.seat_order)
        i, j = order.index(a), order.index(b)
        order[i], order[j] = order[j], order[i]
        return Topology(
            seat_order=tuple(order),  # type: ignore[arg-type]
            team_map=dict(self.team_map),
            teammate_distance_exempt=self.teammate_distance_exempt,
            notes=self.notes,
        )

    def with_seat_order(self, seat_order: Sequence[str]) -> "Topology":
        if len(seat_order) != 4:
            raise CoordinateError(f"seat_order 长度必须为 4，得到 {len(seat_order)}")
        return Topology(
            seat_order=tuple(seat_order),  # type: ignore[arg-type]
            team_map=dict(self.team_map),
            teammate_distance_exempt=self.teammate_distance_exempt,
            notes=self.notes,
        )

    # ------------------------------------------------------------- distance
    def alive_order(self, alive: Iterable[str]) -> list[str]:
        """按座位顺序列出存活玩家，构成一个圆。"""
        aset = set(alive)
        unknown = aset - set(PLAYER_IDS)
        if unknown:
            raise CoordinateError(f"alive 含未知 player_id={sorted(unknown)}")
        return [p for p in self.seat_order if p in aset]

    def seat_distance(self, alive: Iterable[str]) -> dict[str, dict[str, int]]:
        """圆形相对距离：仅存活者计数，取两方向最小步数。死者不参与计数（座位视为被移除）。"""
        ring = self.alive_order(alive)
        n = len(ring)
        out: dict[str, dict[str, int]] = {}
        for src in ring:
            row: dict[str, int] = {}
            i = ring.index(src)
            for dst in ring:
                if src == dst:
                    continue
                j = ring.index(dst)
                forward = (j - i) % n
                backward = n - forward
                row[dst] = min(forward, backward)
            out[src] = row
        return out

    def adjacency(self, alive: Iterable[str]) -> list[tuple[str, str]]:
        """相邻关系（距离 1 的无序对）。"""
        ring = self.alive_order(alive)
        n = len(ring)
        if n < 2:
            return []
        pairs: list[tuple[str, str]] = []
        seen: set[frozenset[str]] = set()
        for k in range(n):
            a, b = ring[k], ring[(k + 1) % n]
            key = frozenset((a, b))
            if len(key) == 2 and key not in seen:
                seen.add(key)
                pairs.append((a, b))
        return pairs

    # ------------------------------------------------------------------ export
    def to_dict(self, alive: Iterable[str] | None = None) -> dict[str, Any]:
        """导出为 Schema $defs/Topology 形态。distance 为未计坐骑的基础座位距离。"""
        d: dict[str, Any] = {
            "seat_order": list(self.seat_order),
            "team_map": dict(self.team_map),
        }
        if alive is not None:
            d["distance"] = self.seat_distance(alive)
        return d


def _check_team_map(tm: Mapping[str, str]) -> None:
    if set(tm) != set(PLAYER_IDS):
        raise CoordinateError(f"team_map 必须恰好覆盖 {PLAYER_IDS}，得到 {sorted(tm)}")
    bad = {k: v for k, v in tm.items() if v not in TEAMS}
    if bad:
        raise CoordinateError(f"team_map 含非法队伍 {bad}，合法值 {TEAMS}")
    if len(set(tm.values())) != 2:
        raise CoordinateError("2v2 必须恰好两个队伍，每队两人")


# ------------------------------------------------------------- 装备/坐骑量
def _card_fact(card_def_id: str, registry: Any) -> Mapping[str, Any]:
    if registry is None:
        raise CoordinateError(
            f"计算坐骑/攻击范围需要注册表，但未提供；card_def_id={card_def_id!r}（§25 禁止填默认值）"
        )
    try:
        return registry.require_card(card_def_id)
    except Exception as exc:  # RegistryError 等
        raise CoordinateError(f"装备牌 {card_def_id!r} 未在牌库定义：{exc}") from exc


def horse_bonus(player_state: Mapping[str, Any], registry: Any) -> tuple[int, int]:
    """返回 (防御马加成, 进攻马减距)。无对应坐骑记 0（缺失牌定义仍报错）。"""
    defensive = 0
    offensive = 0
    for inst in player_state.get("equipment", []) or []:
        cid = inst.get("card_def_id")
        if not cid:
            raise CoordinateError(f"装备实例缺少 card_def_id：{inst!r}")
        fact = _card_fact(cid, registry)
        ctype = fact.get("card_type")
        if ctype == "HORSE_DEFENSIVE":
            defensive += 1
        elif ctype == "HORSE_OFFENSIVE":
            offensive += 1
    # 同向坐骑多匹不静默合并，交由 §14 规则层判定非法
    if defensive > 1 or offensive > 1:
        raise CoordinateError(
            f"同一玩家装备了多匹同向坐骑（防={defensive} 攻={offensive}），应由规则层判定非法（§14）"
        )
    return defensive, offensive


def attack_range_of(player_state: Mapping[str, Any], registry: Any) -> int:
    """攻击范围 = 武器攻击范围，无武器为 1（§14 规则层使用）。"""
    rng = 1
    weapons: list[str] = []
    for inst in player_state.get("equipment", []) or []:
        cid = inst.get("card_def_id")
        if not cid:
            raise CoordinateError(f"装备实例缺少 card_def_id：{inst!r}")
        fact = _card_fact(cid, registry)
        if fact.get("card_type") == "WEAPON":
            weapons.append(cid)
            ar = fact.get("attack_range")
            if ar is None:
                raise CoordinateError(f"武器 {cid!r} 缺少 attack_range，禁止推断（§25）")
            rng = ar
    if len(weapons) > 1:
        raise CoordinateError(f"装备了多把武器 {weapons}，应由规则层判定非法（§14）")
    return rng


def effective_distance(
    topology: Topology,
    alive: Iterable[str],
    src: str,
    dst: str,
    players: Mapping[str, Mapping[str, Any]],
    registry: Any,
) -> int:
    """实际距离 = 座位距离 + 目标防御马 − 自己进攻马，下限 1（对杀类牌生效）。"""
    if src == dst:
        return 0
    base = topology.seat_distance(alive)
    if dst not in base.get(src, {}):
        raise CoordinateError(f"{src} 与 {dst} 之间不存在距离（dst 可能已阵亡）")
    d = base[src][dst]
    if topology.teammate_distance_exempt and topology.relation(src, dst) == "ALLY":
        d = min(d, 1)
    dfn, _ = horse_bonus(players[dst], registry)
    _, soff = horse_bonus(players[src], registry)
    d = d + dfn - soff
    return max(1, d)


def can_reach(
    topology: Topology,
    alive: Iterable[str],
    src: str,
    dst: str,
    players: Mapping[str, Mapping[str, Any]],
    registry: Any,
) -> bool:
    """攻击范围是否够到目标（§14.1 规则层判定输入之一）。"""
    return effective_distance(topology, alive, src, dst, players, registry) <= attack_range_of(
        players[src], registry
    )
