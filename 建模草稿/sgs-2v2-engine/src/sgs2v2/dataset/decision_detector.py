"""§7 / §8 Decision Window Detector：Event Stream → 决策窗口序列。

重要现实约束（§33 Log 信息不足，需在报告中明确）：
    - 真实对局日志只记录「实际发生的动作」，不记录 PASS / 放弃响应 / 主动结束出牌阶段。
      因此本节只能检测「已发生动作」对应的决策窗口；大量「未行动」决策点无法从日志恢复。
    - 日志无阶段标记 → phase 一律 UNKNOWN，需在报告中登记为 log-capability gap。

窗口类型判定（§8）：
    USE_CARD 且 actor==当前回合角色      → PLAY_PHASE_ACTION
    USE_CARD 且 actor!=当前回合角色      → RESPONSE_WINDOW
    SKILL_ACTIVATE                       → SKILL_ACTIVATION
    DISCARD_*                            → CARD_SELECTION（可能是技能强制代价，见下）

不产生窗口的事件：
    REVEAL_HAND（「展示手牌」由技能强制产生，属于效果而非玩家选择，不作为决策点）。
    DISCARD_* 存在「主动选择」与「技能强制代价」的歧义：日志无标记可区分，
    因此保留为 CARD_SELECTION 但在窗口 notes 中显式登记该歧义（§33 不得猜测）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .event_parser import Event, ParsedLog

_ACTION_TYPES = {"USE_CARD", "SKILL_ACTIVATE", "DISCARD_HAND", "DISCARD_EQUIP"}


@dataclass
class DecisionWindow:
    window_id: str
    type: str
    phase: str
    round: Optional[int]
    turn_player: Optional[str]
    line_no: int
    actor: str
    target: Optional[str]
    source_event: Event
    actual_action: dict
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "window_id": self.window_id,
            "type": self.type,
            "phase": self.phase,
            "round": self.round,
            "turn_player": self.turn_player,
            "line_no": self.line_no,
            "actor": self.actor,
            "target": self.target,
            "notes": self.notes,
        }


def _actual_action_from_event(ev: Event) -> Optional[dict]:
    t, pl = ev.type, ev.payload
    if t == "USE_CARD":
        return {"action": "USE_CARD", "card": pl["card"].get("name"),
                "card_uid": None, "target": pl.get("target"),
                "targets": [pl["target"]] if pl.get("target") else None,
                "source": "observed_log", "usable": True, "raw_line": ev.source_line}
    if t == "SKILL_ACTIVATE":
        return {"action": "SKILL_ACTIVATE", "skill": pl.get("skill"),
                "target": pl.get("target"),
                "targets": [pl["target"]] if pl.get("target") else None,
                "source": "observed_log", "usable": True, "raw_line": ev.source_line}
    if t in ("DISCARD_HAND", "DISCARD_EQUIP"):
        names = [c.get("name") for c in pl.get("cards", [])]
        return {"action": "DISCARD_CARD", "card": ",".join(names) if names else None,
                "card_uid": None, "target": None, "source": "observed_log",
                "usable": True, "raw_line": ev.source_line}
    if t == "REVEAL_HAND":
        names = [c.get("name") for c in pl.get("cards", [])]
        return {"action": "SELECT_CARD", "card": ",".join(names) if names else None,
                "card_uid": None, "target": None, "source": "observed_log",
                "usable": True, "raw_line": ev.source_line}
    return None


def detect_windows(parsed: ParsedLog) -> List[DecisionWindow]:
    windows: List[DecisionWindow] = []
    turn_player: Optional[str] = None
    round_no: Optional[int] = None
    w = 0
    for ev in parsed.all_events:
        if ev.type == "TURN_START":
            turn_player = ev.payload["player"]
            round_no = ev.payload["round"]
            continue
        if ev.type not in _ACTION_TYPES:
            continue
        pl = ev.payload
        actor = pl.get("player")
        if not actor:
            continue
        act = _actual_action_from_event(ev)
        if act is None:
            continue
        if ev.type == "USE_CARD":
            if turn_player is not None and actor == turn_player:
                wtype, phase = "PLAY_PHASE_ACTION", "PLAY"
            else:
                wtype, phase = "RESPONSE_WINDOW", "UNKNOWN"
        elif ev.type == "SKILL_ACTIVATE":
            wtype, phase = "SKILL_ACTIVATION", "UNKNOWN"
        else:
            wtype, phase = "CARD_SELECTION", "UNKNOWN"
        notes = []
        if phase == "UNKNOWN":
            notes.append("日志无阶段标记，phase 不可证")
        if ev.type in ("DISCARD_HAND", "DISCARD_EQUIP"):
            notes.append("日志不区分『主动弃置』与『技能强制代价』，该窗口可能为效果而非决策点（§33）")
        w += 1
        windows.append(DecisionWindow(
            window_id=f"w{w:04d}", type=wtype, phase=phase, round=round_no,
            turn_player=turn_player, line_no=ev.line_no, actor=actor,
            target=pl.get("target"), source_event=ev, actual_action=act, notes=notes,
        ))
    return windows
