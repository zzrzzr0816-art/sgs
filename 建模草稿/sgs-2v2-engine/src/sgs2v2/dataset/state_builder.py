"""§9 / §13 State Builder：Event Stream → 累积重建的 observable_state。

严格约束（§2 / §4 / §9）：
    - 仅用日志中「可观察」的事实推进状态；未知初始值一律置 null 并登记 unknown_fields，禁止默认值填充。
    - PlayerEntity 与 CharacterInstance 分离：player_id（座位身份）在武将替换/变身时不得重置；
      本阶段日志未出现替换类事件，但仍按该模型建模。
    - ground_truth（对手真实手牌、牌堆顺序、未来事件）不得出现在 observable_state，
      由 ground_truth.py 侧物理隔离；state_builder 只记录「已知/可观察」。
    - hand_count / 初始体力 等无法从日志得到的字段 → null + unknown_fields（供 Validator 判 MISSING_CONTEXT）。
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .event_parser import Event

EXPECTED_PLAYERS = 4  # 2v2

_SEAT_RE = re.compile(r"^\s*P\s*(\d+)\s*$", re.IGNORECASE)


def _seat_to_int(seat) -> Optional[int]:
    """座位标签 "P3" → 3（§5：seat_id 为整数）。

    仅为「声明标签 → 整数」的机械归一，非推断；无法解析 → None（禁止猜测，§4）。
    """
    if seat is None:
        return None
    if isinstance(seat, int):
        return seat
    m = _SEAT_RE.match(str(seat))
    return int(m.group(1)) if m else None

# 延时类锦囊：对自身「使用」时进入判定区
DELAYED_TRICKS = {"闪电", "乐不思蜀", "兵粮寸断"}
# 可据以判定「敌对关系」的牌（仅用于关系推断，带 inferred 标记）
HOSTILE_CARDS = {"杀", "雷杀", "火杀", "决斗", "南蛮入侵", "万箭齐发", "过河拆桥", "顺手牵羊"}
HOSTILE_SKILLS: set = set()


def _empty_player(player_id: str) -> dict:
    return {
        "player_id": player_id,
        "seat_id": None,
        "team": None,
        "general_id": None,
        "general_name": None,
        "max_hp": None,
        "hp": None,
        "hp_known": False,
        "armor": None,
        "alive": True,
        "gender": None,
        "kingdom": None,
        "equipment": [],
        "judge_zone": [],
        "known_hand": [],
        "hand_count": None,
        "marks": {},
        "flags": {},
        "unknown_fields": [],
    }


class StateBuilder:
    """按事件顺序累积状态；snapshot() 返回某决策点「之前」的可观察状态副本。"""

    def __init__(self, roster_hint: Optional[List[str]] = None,
                 header: Optional[dict] = None):
        self.players: Dict[str, dict] = {}
        self.current_phase = "UNKNOWN"
        self.current_turn_player: Optional[str] = None
        self.round: Optional[int] = None
        self.relations: Dict[str, Dict[str, str]] = {}   # actor -> target -> SELF/ENEMY/UNKNOWN
        self.notes: List[str] = []
        # 声明层事实（仅标签格式 [START]/[SETUP] 提供）：座位/阵营/初始体力/起手张数均为
        # 日志**显式声明**，非推断（见 tag_adapter）。据此消除 roster/seat/team/hand_count 的伪缺失。
        self._declared: dict = dict(header or {})
        _seats = self._declared.get("seats") or {}
        _teams = self._declared.get("teams") or {}
        # 阵容完整度：优先看「声明了几人」；声明满 4 人即视为完整（即使事件里未出现全部名字）。
        self._declared_roster_n = len(_seats) or sum(len(v) for v in _teams.values())
        for pid in (roster_hint or []):
            self._ensure(pid)
        self._apply_header()

    # ------------------------------------------------------------------ helpers
    def _ensure(self, pid: str) -> dict:
        if pid not in self.players:
            self.players[pid] = _empty_player(pid)
        return self.players[pid]

    def _apply_header(self) -> None:
        """把 [START]/[SETUP] 的显式声明写入初始状态（座位/阵营/初始体力/起手张数）。

        只使用日志显式给出的字段；缺哪项就留 null，绝不默认填充（§4）。
        """
        if not self._declared:
            return
        seats: Dict[str, str] = dict(self._declared.get("seats") or {})        # P1..P4 → 武将名
        teams: Dict[str, List[str]] = dict(self._declared.get("teams") or {})   # "A"/"B" → [武将名]
        hp: Dict[str, List[int]] = dict(self._declared.get("initial_hp") or {})
        hand: Dict[str, int] = dict(self._declared.get("initial_hand_count") or {})

        name_seat: Dict[str, str] = {nm: pid for pid, nm in seats.items()}
        name_team: Dict[str, str] = {nm: t for t, members in teams.items() for nm in members}

        for nm in set(name_seat) | set(name_team) | set(hp) | set(hand):
            p = self._ensure(nm)
            if name_seat.get(nm):
                # 座位标签 "P1".."P4" → 整数 1..4（schema seat_id 为 integer|null，§5）
                p["seat_id"] = _seat_to_int(name_seat[nm])
                if "seat_id" in p["unknown_fields"]:
                    p["unknown_fields"].remove("seat_id")
            if name_team.get(nm):
                p["team"] = name_team[nm]
                if "team" in p["unknown_fields"]:
                    p["unknown_fields"].remove("team")
            if nm in hp:
                cur, mx = hp[nm][0], hp[nm][1]
                p["hp"] = cur
                p["max_hp"] = mx
                p["hp_known"] = True
                if "hp" in p["unknown_fields"]:
                    p["unknown_fields"].remove("hp")
            if nm in hand:
                p["hand_count"] = hand[nm]
            p["general_name"] = p.get("general_name") or nm
        self.notes.append("已载入 [START]/[SETUP] 声明层：座位/阵营/初始体力/起手张数（显式声明，非推断）")

    def _mark_unknown(self, pid: str, field_name: str) -> None:
        p = self._ensure(pid)
        if field_name not in p["unknown_fields"]:
            p["unknown_fields"].append(field_name)

    def _invalidate_hand(self, pid: str) -> None:
        """某玩家手牌发生「未揭示」的增减 → 手牌张数不可再证，置 null 并登记（§4/§9 不猜测）。

        适用：未揭示的摸牌、使用手牌、弃置手牌、获得弃牌堆牌。
        [SETUP] 声明的「起手张数」仅在发生上述事件之前有效。
        """
        p = self._ensure(pid)
        p["hand_count"] = None
        self._mark_unknown(pid, "hand_count")

    def _find_equip(self, pid: str, card: dict) -> bool:
        p = self._ensure(pid)
        for i, c in enumerate(p["equipment"]):
            if c.get("name") == card.get("name") and c.get("suit") == card.get("suit") and c.get("rank") == card.get("rank"):
                p["equipment"].pop(i)
                return True
        return False

    # ------------------------------------------------------------------ apply
    def apply(self, ev: Event) -> None:
        t, pl = ev.type, ev.payload
        if t == "MATCH_START":
            if self._declared_roster_n:
                self.notes.append("对局开始；阵容/初始体力已由 [START]/[SETUP] 声明层提供")
            else:
                self.notes.append("对局开始；日志未声明阵容/初始体力 → roster 与 hp 需外部确认")
            return
        if t == "TURN_START":
            self.round = pl["round"]
            self.current_turn_player = pl["player"]
            self.current_phase = "UNKNOWN"  # 日志无阶段标记
            self._ensure(pl["player"])
            self.notes.append("日志无阶段标记（摸牌/出牌/弃牌/结束）→ phase 记为 UNKNOWN")
            return
        if t == "DRAW":
            p = self._ensure(pl["player"])
            if pl.get("revealed") and pl.get("card"):
                p["known_hand"].append(pl["card"])
            else:
                # 摸牌未揭示 → 手牌张数发生变化且不可证（§9 累积重建：仅保留可观察事实）
                self._invalidate_hand(pl["player"])
            return
        if t == "EQUIP":
            p = self._ensure(pl["player"])
            p["equipment"].append(pl["card"])
            self._mark_unknown(pl["player"], "armor")  # 防具耐久/护甲未知
            return
        if t == "GAIN_FROM_DISCARD":
            p = self._ensure(pl["player"])
            p["known_hand"].extend(pl["cards"])
            self._invalidate_hand(pl["player"])
            return
        if t == "REVEAL_HAND":
            p = self._ensure(pl["player"])
            for c in pl["cards"]:
                if c not in p["known_hand"]:
                    p["known_hand"].append(c)
            return
        if t == "DISCARD_HAND":
            p = self._ensure(pl["player"])
            for c in pl["cards"]:
                p["known_hand"] = [h for h in p["known_hand"] if not (h.get("name") == c.get("name") and h.get("suit") == c.get("suit") and h.get("rank") == c.get("rank"))]
            self._invalidate_hand(pl["player"])
            return
        if t == "DISCARD_EQUIP":
            for c in pl["cards"]:
                self._find_equip(pl["player"], c)
            return
        if t == "USE_CARD":
            actor = pl["player"]
            tgt = pl.get("target")
            self._ensure(actor)
            card = pl["card"]
            if pl.get("target_is_self") and card.get("name") in DELAYED_TRICKS:
                self.players[actor]["judge_zone"].append(card)
            if tgt and card.get("name") in HOSTILE_CARDS:
                self.relations.setdefault(actor, {})[tgt] = "ENEMY"
            # 使用牌通常从手牌离开，但日志未声明来源 → 不从已知手牌强删（避免误判），
            # 仅将张数标为不可证（§4 不猜测）。
            self._invalidate_hand(actor)
            return
        if t == "SKILL_ACTIVATE":
            self._ensure(pl["player"])
            if pl.get("target") and pl.get("target") != pl["player"]:
                self.relations.setdefault(pl["player"], {})[pl["target"]] = self.relations.get(pl["player"], {}).get(pl["target"], "UNKNOWN")
            return
        if t == "DAMAGE":
            p = self._ensure(pl["victim"])
            p["hp"] = pl["hp_after"]
            p["hp_known"] = True
            return
        if t == "RECOVER":
            # 体力上升（X→Y，Y>X）：显式记录的两点体力 → 直接以终点为准（§9 累积重建）。
            p = self._ensure(pl["player"])
            p["hp"] = pl["hp_after"]
            p["hp_known"] = True
            return
        if t == "DYING":
            p = self._ensure(pl["player"])
            # 濒死通常意味着 hp<=0；日志随后给出体力值，保持 hp_known 由 DAMAGE 更新
            return
        if t == "ASK_PEACH":
            self._ensure(pl["player"])
            return
        if t == "DEATH":
            p = self._ensure(pl["player"])
            p["alive"] = False
            return
        return

    # ------------------------------------------------------------------ snapshot
    def snapshot(self) -> dict:
        players = {}
        for pid, p in self.players.items():
            q = copy.deepcopy(p)
            # 全局未知登记
            for fld in ("seat_id", "team"):
                if q.get(fld) is None and fld not in q["unknown_fields"]:
                    q["unknown_fields"].append(fld)
            if not q["hp_known"] and "hp" not in q["unknown_fields"]:
                q["unknown_fields"].append("hp")
            players[pid] = q
        return {
            "players": players,
            "current_phase": self.current_phase,
            "current_turn_player": self.current_turn_player,
            "round": self.round,
            # 完整度：事件中恰好 4 人，或「日志显式声明了 4 人阵容」→ 视为完整（非推断，§4）
            "roster_complete": (len(self.players) == EXPECTED_PLAYERS)
                               or (self._declared_roster_n == EXPECTED_PLAYERS),
            "relations_inferred": copy.deepcopy(self.relations),
            "unknown_fields": self._global_unknown(players),
        }

    def _global_unknown(self, players: dict) -> List[str]:
        g: List[str] = []
        if len(players) != EXPECTED_PLAYERS and self._declared_roster_n != EXPECTED_PLAYERS:
            g.append("roster（日志未声明完整 4 人阵容）")
        if self.current_phase == "UNKNOWN":
            g.append("phase（日志无阶段标记）")
        if not any(p.get("hand_count") is not None for p in players.values()):
            g.append("hand_count（无初始手牌声明，仅可累积已知牌）")
        return g

    def relation_of(self, actor: str, target: Optional[str]) -> str:
        if not target:
            return "SELF"
        if target == actor:
            return "SELF"
        return self.relations.get(actor, {}).get(target, "UNKNOWN")
