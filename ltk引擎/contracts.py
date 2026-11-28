"""引擎→算法数据契约（v0.1）。

模拟器（ltk 世界服务）是真相；识别只做 CONFIRMED/CORRECTED。本模块把引擎输出规范化成
算法可直接消费的数据类 + JSON schema，并严格隔离隐藏信息（对手手牌明细不得出现）。

字段来源标注：
- ENGINE_TRUTH: 模拟器/引擎事实；
- RECOGNIZED: 识别确认/校正（CONFIRMED/CORRECTED）；
- UNKNOWN: 未知/待定（如对手手牌只给数量、牌堆顺序未知）。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any

SCHEMA_VERSION = "engine.algo/0.1"
ACTION_SOURCE = "GAME_ENGINE_LEGAL_ACTIONS"
SOURCE_ENGINE = "ENGINE_TRUTH"
SOURCE_RECOGNIZED = "RECOGNIZED"
SOURCE_UNKNOWN = "UNKNOWN"


def canonical(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(obj: Any) -> str:
    return hashlib.sha1(canonical(obj).encode("utf-8")).hexdigest()[:16]


@dataclass
class PlayerView:
    seat: int
    general: str | None
    hp: int | None
    max_hp: int | None
    alive: bool | None
    equips: list[dict] = field(default_factory=list)
    judges: list[dict] = field(default_factory=list)
    hand_count: int = 0
    hand_known: list[dict] = field(default_factory=list)  # 仅当 seat==observer 时为明细
    hand_unknown_count: int = 0
    source: str = SOURCE_ENGINE


@dataclass
class Observation:
    seat: int
    revision: int
    digest: str
    turn: dict            # {seat,round,phase}
    window: dict          # {command,pending}
    players: list[PlayerView]
    own_hand: list[dict]
    unknown: dict         # 未知项说明（对手手牌/牌堆/技能次数等）
    schema_version: str = SCHEMA_VERSION

    def to_json(self) -> dict:
        return asdict(self)


@dataclass
class LegalAction:
    type: str                       # PLAY_CARD / USE_SKILL / BUTTON
    card_uid: int | None = None
    card_face: dict | None = None
    targets: list[int] = field(default_factory=list)
    target_min: int = 0
    target_max: int = 0
    skill: str | None = None
    cost: dict = field(default_factory=dict)
    button: str | None = None
    source: str = ACTION_SOURCE
    completeness: dict = field(default_factory=lambda: {"complete": True, "unknown_limits": []})
    notes: str = ""


@dataclass
class GameEvent:
    seq: int
    frame_id: int | None
    clock: str | None
    kind: str
    actor_seat: int | None = None
    skill: str | None = None
    card: dict | None = None
    targets: list[int] = field(default_factory=list)
    result: list | str | None = None
    damage_nature: str | None = None
    trace_source: str = "SIM"
    engine_source: str = SOURCE_ENGINE
    injected: bool = False


def build_observation(state: dict, seat: int, revision: int = 0) -> Observation:
    """从 export_state 建某座位信息集观察；隐藏信息过滤（对手手牌明细不出现）。"""
    players = []
    own_hand: list[dict] = []
    for p in state.get("players") or []:
        pseat = p.get("seat")
        is_self = pseat == seat
        known = p.get("hand_known") or []
        if is_self:
            own_hand = known
        players.append(PlayerView(
            seat=pseat, general=p.get("general"), hp=p.get("hp"), max_hp=p.get("max_hp"),
            alive=p.get("alive"), equips=(p.get("equips") or []), judges=(p.get("judges") or []),
            hand_count=p.get("hand_count") or 0,
            hand_known=known if is_self else [],  # 对手/队友（非观察者视角）只给数量
            hand_unknown_count=(p.get("hand_unknown_count") or 0) if not is_self else 0,
            source=SOURCE_ENGINE,
        ))
    cur = state.get("current") or {}
    obs = Observation(
        seat=seat, revision=revision,
        turn={"seat": cur.get("seat"), "round": state.get("round") or cur.get("round"),
              "phase": cur.get("phase")},
        window={"command": (state.get("pending") or {}).get("command"),
                "pending": bool((state.get("pending") or {}).get("pending"))},
        players=players, own_hand=own_hand,
        unknown={
            "opponent_hand": "count_only",
            "draw_pile_order": "unknown",
            "skill_usage_counts": "unknown",
            "deck_source": "golden_2v2_160",
        },
    )
    obs.digest = digest(obs.to_json())
    return obs


def _card_face(card: dict | None) -> dict | None:
    if not card:
        return None
    return {k: card.get(k) for k in ("name", "suit", "number", "type", "sub_type")}


def legal_actions_from_ltk(la: dict, seat: int) -> tuple[list[LegalAction], dict]:
    """把服务 legal_actions 规范化为契约动作；来源固定 GAME_ENGINE_LEGAL_ACTIONS。"""
    raw = la.get("actions") or []
    ui = la.get("ui_candidates") or {}
    buttons = {b.get("id"): b.get("enabled") for b in (ui.get("buttons") or [])}
    out: list[LegalAction] = []
    for a in raw:
        out.append(LegalAction(
            type=a.get("type") or "PLAY_CARD",
            card_uid=a.get("card_id"),
            card_face=_card_face(a.get("card")) if a.get("card") else {"name": a.get("card_name")},
            targets=list(a.get("legal_targets") or []),
            target_min=a.get("target_min") or 0, target_max=a.get("target_max") or 0,
            skill=a.get("skill"),
            cost=a.get("cost") or {},
        ))
    for name, enabled in buttons.items():
        if enabled:
            out.append(LegalAction(type="BUTTON", button=name))
    completeness = {
        "source": ACTION_SOURCE,
        "command": la.get("command"),
        "pending": bool(la.get("pending")),
        "complete": True,
        "unknown_limits": [] if la.get("pending") else ["no_pending_request"],
        "ui_candidates": ui,
    }
    return out, completeness


def events_from_service(events: list[dict]) -> list[GameEvent]:
    """服务 export_events → 契约事件流（含 frame_id/trace_source/injected）。"""
    out = []
    for e in events:
        card = e.get("card") or {}
        targets = e.get("to") or e.get("targets") or []
        out.append(GameEvent(
            seq=e.get("seq") or 0, frame_id=e.get("evidence_frame") or e.get("frame"),
            clock=e.get("clock"), kind=e.get("kind") or "", actor_seat=e.get("seat"),
            skill=e.get("skill"), card=_card_face(card) if card else None,
            targets=list(targets) if isinstance(targets, list) else [targets],
            result=e.get("effects_window") or e.get("arg_zh") or e.get("arg"),
            damage_nature=e.get("arg2") if e.get("log_type") in ("#Damage", "#DamageWithNoFrom") else None,
            trace_source=e.get("trace_source") or e.get("source") or "SIM",
            injected=bool(e.get("injected")),
        ))
    return out


def assert_no_hidden_leak(obs: Observation, seat: int) -> None:
    """契约级隐藏信息校验：非观察者座位不得有 hand_known 明细。"""
    for p in obs.players:
        if p.seat != seat and p.hand_known:
            raise AssertionError(f"hidden leak: seat {p.seat} hand_known in seat {seat} observation")


# JSON Schema（供算法侧校验）
OBSERVATION_SCHEMA = {
    "type": "object",
    "required": ["seat", "revision", "digest", "turn", "window", "players", "own_hand", "unknown"],
    "properties": {
        "seat": {"type": "integer"}, "revision": {"type": "integer"}, "digest": {"type": "string"},
        "turn": {"type": "object"}, "window": {"type": "object"},
        "players": {"type": "array"}, "own_hand": {"type": "array"},
        "unknown": {"type": "object"}, "schema_version": {"type": "string"},
    },
}
LEGAL_ACTION_SCHEMA = {
    "type": "object",
    "required": ["type", "source"],
    "properties": {"type": {"type": "string"}, "card_uid": {"type": ["integer", "null"]},
                   "targets": {"type": "array"}, "skill": {"type": ["string", "null"]},
                   "source": {"const": ACTION_SOURCE}},
}
EVENT_SCHEMA = {
    "type": "object",
    "required": ["seq", "kind", "trace_source"],
    "properties": {"seq": {"type": "integer"}, "frame_id": {"type": ["integer", "null"]},
                   "kind": {"type": "string"}, "trace_source": {"type": "string"}},
}
