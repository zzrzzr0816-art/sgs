"""Immutable local screen pipeline contracts. No recognition or rule inference here.

All times are integer nanoseconds. VIDEO_PTS and MONOTONIC are separate domains.
Mappings are recursively frozen; use to_dict() to obtain a detached JSON payload.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
import math
from types import MappingProxyType
from typing import Any, Mapping

CONTRACT_VERSION = "screen-pipeline/1.0"
MAX_ACTION_NS = 10_000_000_000
FACT_STATUSES = frozenset({"CONFIRMED", "UNKNOWN", "CANDIDATE", "STALE", "PREDICTED", "CONFLICT"})
PLAYER_FACT_FIELDS = ("faction", "general", "skills", "hp", "max_hp", "armor",
                      "alive", "seat_id", "hand_count", "hand", "equipment",
                      "judge_zone", "marks")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _text(value: str, name: str) -> None:
    _require(isinstance(value, str) and bool(value.strip()), f"{name} must be nonempty")


def _nonnegative(value: int, name: str) -> None:
    _require(type(value) is int and value >= 0, f"{name} must be a nonnegative integer")


def freeze(value: Any) -> Any:
    """Freeze JSON values, rejecting opaque/mutable objects and nonfinite numbers."""
    if isinstance(value, Mapping):
        _require(all(isinstance(k, str) for k in value), "JSON keys must be strings")
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(freeze(v) for v in value)
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    raise ValueError(f"not a JSON contract value: {type(value).__name__}")


def to_dict(value: Any) -> Any:
    if is_dataclass(value):
        return {f.name: to_dict(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {k: to_dict(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [to_dict(v) for v in value]
    return value


def _freeze_fields(obj: Any, *names: str) -> None:
    for name in names:
        object.__setattr__(obj, name, freeze(getattr(obj, name)))


def _bbox(box: tuple[float, float, float, float]) -> tuple[float, ...]:
    box = tuple(box)
    _require(len(box) == 4 and all(type(x) in (int, float) and math.isfinite(x) for x in box), "bbox must be finite xyxy")
    _require(0 <= box[0] < box[2] and 0 <= box[1] < box[3], "bbox must have positive area")
    return box


@dataclass(frozen=True, slots=True, kw_only=True)
class Frame:
    session_id: str
    frame_id: str
    source: str
    layout_version: str
    image_ref: str
    width: int
    height: int
    pts_ns: int | None = None
    capture_monotonic_ns: int | None = None
    window_id: str | None = None
    dropped_before: int = 0
    contract_version: str = CONTRACT_VERSION

    def __post_init__(self):
        for name in ("session_id", "frame_id", "layout_version", "image_ref"):
            _text(getattr(self, name), name)
        _require(self.contract_version == CONTRACT_VERSION, "unsupported contract version")
        _require(self.source in {"VIDEO", "LIVE", "TEST"}, "unknown frame source")
        _require((self.pts_ns is None) != (self.capture_monotonic_ns is None), "exactly one clock is required")
        if self.source == "VIDEO":
            _require(self.pts_ns is not None, "video requires PTS")
        if self.source == "LIVE":
            _require(self.capture_monotonic_ns is not None and bool(self.window_id), "live requires monotonic time and window")
        _nonnegative(self.time_ns, "frame time")
        _nonnegative(self.dropped_before, "dropped_before")
        _require(type(self.width) is int and type(self.height) is int and self.width > 0 and self.height > 0, "invalid frame size")

    @property
    def time_ns(self) -> int:
        return self.pts_ns if self.pts_ns is not None else self.capture_monotonic_ns

    @property
    def time_domain(self) -> str:
        return "VIDEO_PTS" if self.pts_ns is not None else "MONOTONIC"


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceRef:
    session_id: str
    frame_ids: tuple[str, ...]
    time_domain: str
    start_ns: int
    end_ns: int
    image_refs: tuple[str, ...] = ()

    def __post_init__(self):
        _text(self.session_id, "session_id")
        _require(self.time_domain in {"VIDEO_PTS", "MONOTONIC"}, "unknown clock")
        _nonnegative(self.start_ns, "start_ns")
        _nonnegative(self.end_ns, "end_ns")
        _require(self.end_ns >= self.start_ns, "reversed evidence interval")
        object.__setattr__(self, "frame_ids", tuple(self.frame_ids))
        object.__setattr__(self, "image_refs", tuple(self.image_refs))
        _require(bool(self.frame_ids), "evidence requires frames")
        for value in (*self.frame_ids, *self.image_refs):
            _text(value, "evidence reference")


@dataclass(frozen=True, slots=True, kw_only=True)
class Fact:
    """A single player field with its evidence, candidates and confirmation status.

    CONFIRMED facts carry a value, evidence and the ruleset version they were read
    under. CONFLICT facts keep the last value for display but are never usable for
    simulation; consumers must gate on ``usable`` / ``PlayerSlot.blocking_fields``.
    """
    field_name: str
    status: str
    value: Any = None
    candidates: tuple[Mapping[str, Any], ...] = ()
    evidence: EvidenceRef | None = None
    method: str | None = None
    ruleset_version: str | None = None
    reason: str | None = None

    def __post_init__(self):
        _require(self.field_name in PLAYER_FACT_FIELDS, f"unknown player fact field: {self.field_name}")
        _require(self.status in FACT_STATUSES, "invalid fact status")
        _require(self.candidates is not None, "candidates must not be None")
        object.__setattr__(self, "candidates", tuple(freeze(c) for c in self.candidates))
        _freeze_fields(self, "value")
        _require(all(isinstance(c, Mapping) for c in self.candidates), "candidates must be mappings")
        if self.status == "CONFIRMED":
            _require(self.value is not None, "confirmed fact requires a value")
            _require(self.evidence is not None, "confirmed fact requires evidence")
            _require(bool(self.ruleset_version), "confirmed fact requires a ruleset version")
        if self.status == "CANDIDATE":
            _require(bool(self.candidates), "candidate fact requires candidates")
            _require(self.evidence is not None, "candidate fact requires evidence")
        if self.status == "STALE":
            _require(self.evidence is not None, "stale fact requires the evidence it aged out from")
        if self.status == "CONFLICT":
            _require(self.evidence is not None, "conflict fact requires evidence")
            _require(bool(self.reason), "conflict fact requires a reason")

    @property
    def usable(self) -> bool:
        return self.status == "CONFIRMED"


@dataclass(frozen=True, slots=True, kw_only=True)
class PlayerSlot:
    """One seat with every contract field covered; missing data is explicit UNKNOWN."""
    seat: str
    fields: Mapping[str, Fact]

    def __post_init__(self):
        _text(self.seat, "seat")
        _require(isinstance(self.fields, Mapping), "player fields must be a mapping")
        for name, fact in self.fields.items():
            _require(isinstance(fact, Fact), "player field must be a Fact")
            _require(name == fact.field_name, f"player field key does not match fact: {name}")
        missing = [name for name in PLAYER_FACT_FIELDS if name not in self.fields]
        _require(not missing, f"player slot missing fields: {', '.join(missing)}")
        object.__setattr__(self, "fields", MappingProxyType(dict(self.fields)))

    @classmethod
    def from_facts(cls, seat: str, facts: Mapping[str, Fact] | None = None) -> "PlayerSlot":
        facts = dict(facts or {})
        unknown = {name: Fact(field_name=name, status="UNKNOWN")
                   for name in PLAYER_FACT_FIELDS if name not in facts}
        return cls(seat=seat, fields={**unknown, **facts})

    @property
    def blocking_fields(self) -> tuple[str, ...]:
        """Fields that must block simulation: never read as known values."""
        return tuple(name for name, fact in self.fields.items()
                     if fact.status in {"UNKNOWN", "CONFLICT", "STALE"})


@dataclass(frozen=True, slots=True, kw_only=True)
class Observation:
    session_id: str
    frame_id: str
    observation_id: str
    region: str
    object_type: str
    bbox: tuple[float, float, float, float]
    status: str
    method: str
    visible_fields: Mapping[str, Any]
    candidates: tuple[Mapping[str, Any], ...] = ()
    occluded: bool = False
    vision_model_version: str | None = None

    def __post_init__(self):
        for name in ("session_id", "frame_id", "observation_id", "region", "object_type", "method"):
            _text(getattr(self, name), name)
        _require(self.status in FACT_STATUSES, "invalid observation status")
        _require(type(self.occluded) is bool, "occluded must be boolean")
        object.__setattr__(self, "bbox", _bbox(self.bbox))
        _freeze_fields(self, "visible_fields", "candidates")
        _require(isinstance(self.visible_fields, Mapping), "visible_fields must be a mapping")
        _require(all(isinstance(c, Mapping) for c in self.candidates), "candidates must be mappings")


@dataclass(frozen=True, slots=True, kw_only=True)
class CardTrack:
    session_id: str
    track_id: str
    region: str
    owner: str | None
    last_frame_id: str
    status: str
    face_candidates: tuple[Mapping[str, Any], ...] = ()
    equivalence_group: str | None = None
    identity_kind: str = "VISUAL_TRACK"

    def __post_init__(self):
        for name in ("session_id", "track_id", "region", "last_frame_id"):
            _text(getattr(self, name), name)
        _require(self.identity_kind == "VISUAL_TRACK", "visual track is not a server UID")
        _require(self.status in FACT_STATUSES, "invalid track status")
        _freeze_fields(self, "face_candidates")
        _require(all(isinstance(c, Mapping) for c in self.face_candidates), "face candidates must be mappings")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedEvent:
    session_id: str
    event_id: str
    event_type: str
    evidence: EvidenceRef
    status: str
    rule_event_id: str | None = None
    actor: str | None = None
    targets: tuple[str, ...] = ()
    materials: tuple[Mapping[str, Any], ...] = ()
    virtual_use: Mapping[str, Any] | None = None
    parent_event_id: str | None = None
    fields: Mapping[str, Any] = None

    def __post_init__(self):
        for name in ("session_id", "event_id", "event_type"):
            _text(getattr(self, name), name)
        _require(isinstance(self.evidence, EvidenceRef) and self.evidence.session_id == self.session_id, "event evidence session mismatch")
        _require(self.status in FACT_STATUSES, "invalid event status")
        if self.rule_event_id is not None:
            from 世界模型.timing import EVENTS
            _require(self.rule_event_id in EVENTS, "unknown standard Event ID")
            _require(self.status == "CONFIRMED", "unconfirmed event cannot assert a rule event")
        if self.fields is None:
            object.__setattr__(self, "fields", {})
        _freeze_fields(self, "targets", "materials", "virtual_use", "fields")
        _require(isinstance(self.fields, Mapping), "event fields must be a mapping")
        _require(self.virtual_use is None or isinstance(self.virtual_use, Mapping), "virtual use must be a mapping")
        _require(all(isinstance(m, Mapping) for m in self.materials), "materials must be mappings")
        for target in self.targets:
            _text(target, "target")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedState:
    session_id: str
    revision: int
    frame_id: str
    players: Mapping[str, Any]
    ruleset_version: str
    turn: Mapping[str, Any]
    phase: Mapping[str, Any]
    window: Mapping[str, Any]
    card_constraints: tuple[Mapping[str, Any], ...] = ()
    source_event_ids: tuple[str, ...] = ()
    player_facts: Mapping[str, PlayerSlot] | None = None

    def __post_init__(self):
        _text(self.session_id, "session_id")
        _text(self.frame_id, "frame_id")
        _text(self.ruleset_version, "ruleset_version")
        _nonnegative(self.revision, "revision")
        _require(isinstance(self.players, Mapping) and len(self.players) == 4, "state requires four explicit player slots")
        _require(all(isinstance(p, Mapping) for p in self.players.values()), "player slots must be mappings")
        _require(all(isinstance(v, Mapping) for v in (self.turn, self.phase, self.window)), "state context must be mappings")
        _freeze_fields(self, "players", "turn", "phase", "window", "card_constraints", "source_event_ids")
        if self.player_facts is not None:
            _require(set(self.player_facts) == set(self.players), "player_facts must cover the same seats as players")
            for seat, slot in self.player_facts.items():
                _require(isinstance(slot, PlayerSlot) and slot.seat == seat, f"player_facts seat mismatch: {seat}")
            object.__setattr__(self, "player_facts", MappingProxyType(dict(self.player_facts)))


@dataclass(frozen=True, slots=True, kw_only=True)
class Decision:
    session_id: str
    decision_id: str
    state_revision: int
    ruleset_version: str
    planner_version: str
    actor: str
    window_id: str
    legal_action_ids: tuple[str, ...]
    selected_action_id: str | None
    evaluated_count: int
    root_complete: bool
    window_first_seen_monotonic_ns: int
    deadline_monotonic_ns: int
    conditions: Mapping[str, Any]
    invalidation_keys: tuple[str, ...] = ()
    coverage: Mapping[str, Any] = None

    def __post_init__(self):
        for name in ("session_id", "decision_id", "ruleset_version", "planner_version", "actor", "window_id"):
            _text(getattr(self, name), name)
        for name in ("state_revision", "evaluated_count", "window_first_seen_monotonic_ns", "deadline_monotonic_ns"):
            _nonnegative(getattr(self, name), name)
        elapsed = self.deadline_monotonic_ns - self.window_first_seen_monotonic_ns
        _require(0 < elapsed <= MAX_ACTION_NS, "deadline must start at first window evidence and be <=10 seconds")
        ids = tuple(self.legal_action_ids)
        for action_id in ids:
            _text(action_id, "legal action ID")
        _require(type(self.root_complete) is bool, "root_complete must be boolean")
        _require(isinstance(self.conditions, Mapping), "conditions must be a mapping")
        _require(len(ids) == len(set(ids)), "duplicate legal action ID")
        _require(0 <= self.evaluated_count <= len(ids), "invalid root coverage")
        _require(not self.root_complete or self.evaluated_count == len(ids), "root completion requires every legal root")
        _require(self.selected_action_id is None or self.selected_action_id in ids, "selected action is not currently legal")
        object.__setattr__(self, "legal_action_ids", ids)
        if self.coverage is None:
            object.__setattr__(self, "coverage", {})
        _freeze_fields(self, "conditions", "invalidation_keys", "coverage")
        _require(isinstance(self.coverage, Mapping), "coverage must be a mapping")

    def is_current(self, *, session_id: str, state_revision: int, ruleset_version: str,
                   window_id: str, legal_action_ids: tuple[str, ...], now_monotonic_ns: int) -> bool:
        return (session_id == self.session_id and state_revision == self.state_revision
                and ruleset_version == self.ruleset_version and window_id == self.window_id
                and set(legal_action_ids) == set(self.legal_action_ids)
                and self.window_first_seen_monotonic_ns <= now_monotonic_ns < self.deadline_monotonic_ns)


Plan = Decision


@dataclass(frozen=True, slots=True, kw_only=True)
class Execution:
    session_id: str
    execution_id: str
    decision_id: str
    window_id: str
    frame_id: str
    layout_version: str
    status: str
    dry_run: bool
    steps: tuple[Mapping[str, Any], ...] = ()
    confirmation: EvidenceRef | None = None
    reason: str | None = None

    def __post_init__(self):
        for name in ("session_id", "execution_id", "decision_id", "window_id", "frame_id", "layout_version"):
            _text(getattr(self, name), name)
        _require(self.status in {"PREPARED", "INPUT_SENT", "WAITING_CONFIRMATION", "CONFIRMED", "SIMULATED", "REJECTED", "TIMEOUT", "CANCELLED"}, "unknown execution status")
        _require(type(self.dry_run) is bool, "dry_run must be boolean")
        if self.confirmation is not None:
            _require(isinstance(self.confirmation, EvidenceRef) and self.confirmation.session_id == self.session_id, "confirmation session mismatch")
        if self.status == "CONFIRMED":
            _require(not self.dry_run and self.confirmation is not None, "real success requires effect evidence")
        if self.status == "SIMULATED":
            _require(self.dry_run, "simulated result requires dry run")
        _freeze_fields(self, "steps")
        _require(all(isinstance(step, Mapping) for step in self.steps), "steps must be mappings")


def validate_observation_frame(observation: Observation, frame: Frame) -> None:
    _require((observation.session_id, observation.frame_id) == (frame.session_id, frame.frame_id), "observation frame mismatch")
    _require(observation.bbox[2] <= frame.width and observation.bbox[3] <= frame.height, "observation outside frame")
