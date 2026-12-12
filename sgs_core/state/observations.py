"""屏幕事实 → 世界观测（识别建立在引擎之上的事实层）。

设计原则（与 2v2 实机闭环目标一致）：

* 识别只产出 **ObservationFact**（带证据、置信度、状态），不直接改引擎；
* 事实状态分三档：``CONFIRMED``（多证据一致）、``FUZZY``（引擎里带标记的
  未知/候选，例如对手手牌）、``RECONCILE_PENDING``（与引擎数量/区域对不上，
  待下一次观察对账）；
* 每条事实保留 ``evidence`` 列表（指向线、牌面、提示文字、区域数量、技能
  横幅……），可反查“为什么这么判定”，用于溯源；
* ``FuzzyCard`` 表示引擎中“知道有这张牌但不知道牌面”的实体；技能效果或
  公共信息到来时用 ``narrow`` 收窄候选，候选唯一时转为已知；
* ``ObservationLedger`` 汇总事实、模糊牌与对账问题，可序列化，便于回放/
  checkpoint 与回归测试。

本模块不依赖具体识别实现（OpenCV/OCR 在 vision 层），也可以被世界会话、
决策层与测试直接使用。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Iterable, Mapping

SCHEMA = 'sgs-screen-observation/1'

# 事实/模糊牌状态
CONFIRMED = 'CONFIRMED'
FUZZY = 'FUZZY'
RECONCILE_PENDING = 'RECONCILE_PENDING'
UNKNOWN = 'UNKNOWN'
STATES = (CONFIRMED, FUZZY, RECONCILE_PENDING, UNKNOWN)

# 证据来源
EVIDENCE_TARGET_LINE = 'TARGET_LINE'
EVIDENCE_CARD_FACE = 'CARD_FACE'
EVIDENCE_PROMPT_TEXT = 'PROMPT_TEXT'
EVIDENCE_PHASE_BANNER = 'PHASE_BANNER'
EVIDENCE_TURN_BANNER = 'TURN_BANNER'
EVIDENCE_SKILL_BANNER = 'SKILL_BANNER'
EVIDENCE_ZONE_COUNT = 'ZONE_COUNT'
EVIDENCE_PUBLIC_LOG = 'PUBLIC_LOG'
EVIDENCE_DAMAGE_ANIM = 'DAMAGE_ANIM'
EVIDENCE_SEAT_ANCHOR = 'SEAT_ANCHOR'
EVIDENCE_ENGINE = 'ENGINE_TRACE'
EVIDENCE_SOURCES = (EVIDENCE_TARGET_LINE, EVIDENCE_CARD_FACE,
                    EVIDENCE_PROMPT_TEXT, EVIDENCE_PHASE_BANNER,
                    EVIDENCE_TURN_BANNER, EVIDENCE_SKILL_BANNER,
                    EVIDENCE_ZONE_COUNT, EVIDENCE_PUBLIC_LOG,
                    EVIDENCE_DAMAGE_ANIM, EVIDENCE_SEAT_ANCHOR,
                    EVIDENCE_ENGINE)

# 事实种类（与游戏流程对应）
FACT_KINDS = {
    'turn_start', 'turn_end', 'phase_start', 'phase_end',
    'use_card', 'respond', 'skill', 'target_hint',
    'draw', 'discard', 'gain_hand', 'lose_hand', 'equip', 'judge',
    'damage', 'heal', 'death', 'game_start', 'game_end',
}
ZONES = ('HAND', 'EQUIPMENT', 'JUDGE', 'DRAW_PILE', 'DISCARD_PILE',
         'SPECIAL', 'PROCESSING')


def _digest(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def _clean_seat(value):
    try:
        seat = int(value)
    except (TypeError, ValueError):
        return None
    return seat if 1 <= seat <= 8 else None


@dataclass
class Evidence:
    """一条判定证据：来源 + 细节 + 置信度（0~1）。"""
    source: str
    detail: dict = field(default_factory=dict)
    confidence: float = 1.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, row: Mapping) -> 'Evidence':
        return cls(source=str(row.get('source') or UNKNOWN),
                   detail=dict(row.get('detail') or {}),
                   confidence=float(row.get('confidence', 1.0)))

    def validate(self) -> list[str]:
        errors = []
        if self.source not in EVIDENCE_SOURCES:
            errors.append(f'unknown evidence source: {self.source}')
        if not 0.0 <= float(self.confidence) <= 1.0:
            errors.append('evidence confidence out of range')
        return errors


@dataclass
class ObservationFact:
    """识别产出的一条世界事实。"""
    seq: int
    kind: str
    actor_seat: int | None = None
    target_seats: tuple = ()
    card: dict | None = None
    skill: str | None = None
    status: str = FUZZY
    confidence: float = 0.5
    evidence: list = field(default_factory=list)
    observed_at: float = field(default_factory=time.time)
    fact_id: str = ''

    def __post_init__(self):
        self.actor_seat = _clean_seat(self.actor_seat)
        self.target_seats = tuple(
            seat for seat in (_clean_seat(t) for t in (self.target_seats or ()))
            if seat is not None)
        if not self.fact_id:
            self.fact_id = self.signature()[:12]

    # ---- 证据与判定 ----
    def add_evidence(self, evidence: Evidence) -> 'ObservationFact':
        for existing in self.evidence:
            if (existing.source == evidence.source
                    and existing.detail == evidence.detail):
                existing.confidence = max(existing.confidence,
                                          evidence.confidence)
                return self
        self.evidence.append(evidence)
        self.confidence = max(self.confidence, evidence.confidence)
        return self

    def signature(self) -> str:
        # 一局里事实会累积到几百条，而 record() 每条新事实都要和已有事实比签名。
        # 直接 json.dumps+sha256 的话，扫描成本是 O(n) × ~8µs；这里用“签名输入”做缓存键：
        # 输入没变就复用摘要，变了（例如 target_seats 被回填）自动重算。
        state = (self.kind, self.actor_seat, tuple(self.target_seats or ()),
                 (self.card or {}).get('name') if isinstance(self.card, dict) else None,
                 self.skill)
        cached = getattr(self, '_signature_memo', None)
        if cached is not None and cached[0] == state:
            return cached[1]
        payload = {
            'kind': self.kind, 'actor': self.actor_seat,
            'targets': list(self.target_seats),
            'card': (self.card or {}).get('name'),
            'skill': self.skill,
        }
        value = _digest(payload)
        self._signature_memo = (state, value)
        return value

    def promote(self, status: str, confidence: float | None = None):
        if status not in STATES:
            raise ValueError(f'bad fact status: {status}')
        self.status = status
        if confidence is not None:
            self.confidence = max(0.0, min(1.0, float(confidence)))

    def to_dict(self) -> dict:
        row = asdict(self)
        row['target_seats'] = list(self.target_seats)
        row['evidence'] = [item.to_dict() for item in self.evidence]
        row['schema'] = SCHEMA
        return row

    @classmethod
    def from_dict(cls, row: Mapping) -> 'ObservationFact':
        data = dict(row or {})
        data.pop('schema', None)
        data['target_seats'] = tuple(data.get('target_seats') or ())
        data['evidence'] = [Evidence.from_dict(item)
                            for item in (data.get('evidence') or ())]
        return cls(**{key: data[key] for key in (
            'seq', 'kind', 'actor_seat', 'target_seats', 'card', 'skill',
            'status', 'confidence', 'evidence', 'observed_at', 'fact_id')
            if key in data})

    def validate(self) -> list[str]:
        errors = []
        if self.kind not in FACT_KINDS:
            errors.append(f'unknown fact kind: {self.kind}')
        if self.status not in STATES:
            errors.append(f'bad fact status: {self.status}')
        if not 0.0 <= float(self.confidence) <= 1.0:
            errors.append('fact confidence out of range')
        for item in self.evidence:
            errors.extend(item.validate())
        return errors


@dataclass
class FuzzyCard:
    """引擎中的模糊牌：位置/归属已知，牌面未知或只有候选集合。"""
    card_id: str
    seat: int
    zone: str = 'HAND'
    count: int = 1
    name_candidates: list | None = None
    suit_candidates: list | None = None
    rank_candidates: list | None = None
    known: dict = field(default_factory=dict)
    status: str = FUZZY
    provenance: list = field(default_factory=list)

    def __post_init__(self):
        self.seat = _clean_seat(self.seat) or 0
        if self.zone not in ZONES:
            self.zone = 'HAND'
        if not self.card_id:
            self.card_id = f'FUZZY:{self.seat}:{self.zone}:{_digest(asdict(self))[:6]}'
        # known 优先：一旦确认牌面，候选集合清空
        name = self.known.get('name')
        if name:
            self.name_candidates = [name]
        self._add_provenance('CREATED', {})

    def _add_provenance(self, kind: str, detail: dict):
        self.provenance.append({'kind': kind, 'detail': dict(detail),
                                'at': round(time.time(), 3)})

    def candidate_names(self) -> list:
        return list(self.name_candidates or ())

    def narrow(self, *, names: Iterable[str] | None = None,
               suits: Iterable[str] | None = None,
               ranks: Iterable[int] | None = None,
               note: str = '') -> bool:
        """按技能/公共信息收窄候选；候选唯一时自动转为已知。"""
        changed = False
        if names is not None:
            names = [str(name) for name in names if name]
            if names:
                if self.name_candidates is None:
                    self.name_candidates = list(dict.fromkeys(names))
                else:
                    keep = [name for name in self.name_candidates if name in names]
                    if keep != self.name_candidates:
                        self.name_candidates = keep
                        changed = True
        if suits is not None:
            suits = [str(suit) for suit in suits if suit]
            if suits:
                if self.suit_candidates is None:
                    self.suit_candidates = list(dict.fromkeys(suits))
                else:
                    keep = [suit for suit in self.suit_candidates if suit in suits]
                    if keep != self.suit_candidates:
                        self.suit_candidates = keep
                        changed = True
        if ranks is not None:
            ranks = [int(rank) for rank in ranks if rank is not None]
            if ranks:
                if self.rank_candidates is None:
                    self.rank_candidates = list(dict.fromkeys(ranks))
                else:
                    keep = [rank for rank in self.rank_candidates if rank in ranks]
                    if keep != self.rank_candidates:
                        self.rank_candidates = keep
                        changed = True
        if changed:
            self._add_provenance('NARROW', {'note': note})
        names_now = self.name_candidates
        if names_now is not None and len(names_now) == 1:
            self.known['name'] = names_now[0]
            self.status = CONFIRMED
            self._add_provenance('CONFIRMED', {'name': names_now[0]})
        return changed

    def consume(self, count: int = 1, note: str = '') -> int:
        before = self.count
        self.count = max(0, self.count - int(count))
        self._add_provenance('CONSUMED', {'count': int(count), 'note': note,
                                          'before': before, 'after': self.count})
        return before - self.count

    def to_dict(self) -> dict:
        row = asdict(self)
        row['schema'] = SCHEMA
        return row

    @classmethod
    def from_dict(cls, row: Mapping) -> 'FuzzyCard':
        data = dict(row or {})
        data.pop('schema', None)
        return cls(**{key: data[key] for key in (
            'card_id', 'seat', 'zone', 'count', 'name_candidates',
            'suit_candidates', 'rank_candidates', 'known', 'status',
            'provenance') if key in data})

    def validate(self) -> list[str]:
        errors = []
        if self.status not in STATES:
            errors.append(f'bad fuzzy status: {self.status}')
        if self.zone not in ZONES:
            errors.append(f'bad zone: {self.zone}')
        if self.count < 0:
            errors.append('negative count')
        return errors


class ObservationLedger:
    """一次实机会话的事实/模糊牌/对账记录。"""

    def __init__(self, session_id: str = ''):
        self.session_id = session_id or f'session-{int(time.time())}'
        self.seq = 0
        self.facts: list[ObservationFact] = []
        self.fuzzy: dict[str, FuzzyCard] = {}
        self.reconcile_issues: list[dict] = []
        self._reconcile_last: dict = {}

    # ---- 事实 ----
    def record(self, kind: str, *, actor_seat=None, target_seats=(),
               card=None, skill=None, evidence=None, status=FUZZY,
               confidence=0.5) -> ObservationFact:
        self.seq += 1
        fact = ObservationFact(
            seq=self.seq, kind=kind, actor_seat=actor_seat,
            target_seats=target_seats, card=card, skill=skill,
            status=status, confidence=confidence,
            evidence=list(evidence or ()))
        signature = fact.signature()
        for existing in self.facts:
            if existing.signature() == signature:
                for item in fact.evidence:
                    existing.add_evidence(item)
                existing.promote(status if status == CONFIRMED else existing.status,
                                 confidence)
                existing.observed_at = fact.observed_at
                return existing
        self.facts.append(fact)
        return fact

    def record_evidence(self, fact: ObservationFact,
                        evidence: Evidence) -> ObservationFact:
        fact.add_evidence(evidence)
        if all(item.validate() == [] for item in fact.evidence):
            fact.promote(CONFIRMED, evidence.confidence)
        return fact

    def confirmed_facts(self) -> list[ObservationFact]:
        return [fact for fact in self.facts if fact.status == CONFIRMED]

    def pending_facts(self) -> list[ObservationFact]:
        return [fact for fact in self.facts
                if fact.status in (FUZZY, RECONCILE_PENDING)]

    # ---- 模糊牌 ----
    def add_fuzzy_card(self, card: FuzzyCard) -> FuzzyCard:
        self.fuzzy[card.card_id] = card
        return card

    def declare_unknown_hand(self, seat: int, count: int) -> list[FuzzyCard]:
        """把对手 N 张未知手牌登记为模糊实体（不是假装已知）。

        同一座位多次调用时按已有记录追加，不覆盖/不重复使用 card_id。
        """
        created = []
        existing = [card for card in self.fuzzy.values()
                    if card.seat == seat and card.zone == 'HAND']
        offset = len(existing)
        for index in range(max(0, int(count))):
            card = FuzzyCard(card_id=f'FUZZY:{seat}:HAND:{offset + index}',
                             seat=seat, zone='HAND', count=1,
                             name_candidates=None)
            self.add_fuzzy_card(card)
            created.append(card)
        return created

    def fuzzy_in(self, seat: int, zone: str = 'HAND') -> list[FuzzyCard]:
        return [card for card in self.fuzzy.values()
                if card.seat == seat and card.zone == zone and card.count > 0]

    def narrow(self, seat: int, zone: str = 'HAND', *,
               names=None, suits=None, ranks=None, note='') -> list[FuzzyCard]:
        changed = []
        for card in self.fuzzy_in(seat, zone):
            if card.narrow(names=names, suits=suits, ranks=ranks, note=note):
                changed.append(card)
        return changed

    def consume(self, seat: int, zone: str = 'HAND', count: int = 1,
                note: str = '') -> list[FuzzyCard]:
        consumed = []
        remaining = max(0, int(count))
        for card in self.fuzzy_in(seat, zone):
            if remaining <= 0:
                break
            taken = card.consume(min(remaining, card.count), note=note)
            remaining -= taken
            consumed.append(card)
        return consumed

    def trace(self, card_id: str) -> dict:
        card = self.fuzzy.get(card_id)
        if card is None:
            return {'card_id': card_id, 'found': False}
        return {'card_id': card_id, 'found': True, 'found_status': card.status,
                'known': dict(card.known), 'candidates': card.candidate_names(),
                'provenance': [dict(row) for row in card.provenance]}

    # ---- 用牌/目标交叉验证 ----
    def recent_use_fact(self, *, actor_seat=None, card_name=None,
                        skill=None, kinds=('use_card', 'skill')) -> 'ObservationFact | None':
        """最近的用牌/技能事实（可按使用者/牌名过滤），用于目标交叉验证。"""
        for fact in reversed(self.facts):
            if fact.kind not in kinds:
                continue
            if actor_seat is not None and fact.actor_seat != actor_seat:
                continue
            if skill is not None and fact.skill != skill:
                continue
            if card_name is not None and (fact.card or {}).get('name') != card_name:
                continue
            return fact
        return None

    def link_target_hint(self, hint: 'ObservationFact', *,
                         actor_seat=None) -> 'ObservationFact | None':
        """把指向线目标提示并入已知使用者的用牌/技能事实。

        只有“指向线目标 + 已知使用者”同时存在才合并；使用者未知时保持
        提示为 FUZZY，不猜“谁指向谁”。
        """
        if actor_seat is None:
            return None
        use = self.recent_use_fact(actor_seat=actor_seat)
        if use is None:
            return None
        targets = list(use.target_seats)
        for seat in hint.target_seats:
            if seat not in targets:
                targets.append(seat)
        use.target_seats = tuple(targets)
        for evidence in hint.evidence:
            use.add_evidence(evidence)
        if hint.confidence >= 0.6:
            use.promote(CONFIRMED, hint.confidence)
        hint.promote(use.status, hint.confidence)
        return use

    def link_target_to_fact(self, hint: 'ObservationFact',
                            fact: 'ObservationFact') -> 'ObservationFact':
        """把指向线目标提示合并到指定的用牌/技能事实（证据并入、状态升级）。"""
        targets = list(fact.target_seats)
        for seat in hint.target_seats:
            if seat not in targets:
                targets.append(seat)
        fact.target_seats = tuple(targets)
        for evidence in hint.evidence:
            fact.add_evidence(evidence)
        if hint.confidence >= 0.5:
            fact.promote(CONFIRMED, hint.confidence)
        hint.promote(fact.status, hint.confidence)
        return fact

    def record_played_card(self, seat: int, card_name: str | None,
                           *, evidence: 'Evidence | None' = None,
                           skill: str | None = None,
                           record_fact: bool = True) -> dict:
        """对手打出一张牌：按牌名收窄并消耗一张模糊手牌，保留溯源链。"""
        note = f'played:{card_name or "UNKNOWN"}'
        pool = self.fuzzy_in(seat, 'HAND')
        chosen = None
        if card_name:
            chosen = next((card for card in pool
                           if card_name in (card.name_candidates or ())),
                          None)
            if chosen is None:
                chosen = next((card for card in pool
                               if card.name_candidates is None), None)
        if chosen is None and pool:
            chosen = pool[0]
        fact_card = {'name': card_name} if card_name else None
        fact = (self.record('use_card', actor_seat=seat, card=fact_card,
                            skill=skill, status=FUZZY, confidence=0.4,
                            evidence=[evidence] if evidence else [])
                if record_fact else None)
        if chosen is not None:
            if card_name:
                chosen.narrow(names=[card_name], note=note)
            chosen.consume(1, note=note)
            chosen._add_provenance('PLAYED', {'card': card_name,
                                              'skill': skill})
        return {'fact': fact.to_dict() if fact is not None else None,
                'card': chosen.to_dict() if chosen is not None else None,
                'trace': self.trace(chosen.card_id) if chosen is not None else
                {'found': False}}

    # ---- 数量对账 ----
    def reconcile_zone(self, zone: str, *, engine_count: int,
                       screen_count: int | None,
                       evidence: dict | None = None) -> dict:
        """引擎区域数量 ↔ 屏幕数量。不一致进入待对账，不直接改引擎。"""
        if screen_count is None:
            return {'zone': zone, 'status': UNKNOWN, 'reason': '屏幕数量不可读'}
        delta = int(screen_count) - int(engine_count)
        issue = {'zone': zone, 'status': CONFIRMED if delta == 0
                 else RECONCILE_PENDING,
                 'engine_count': int(engine_count),
                 'screen_count': int(screen_count), 'delta': delta,
                 'evidence': dict(evidence or {}),
                 'at': round(time.time(), 3)}
        if delta == 0:
            self._reconcile_last.pop(zone, None)
            return issue
        # 同一区域连续同一差值的失配只保留一条（持续待对账），
        # 差值变化时才追加，避免逐帧把同一问题记成几十条。
        previous = self._reconcile_last.get(zone)
        if previous is not None and previous.get('delta') == delta:
            previous.update(issue)
            return issue
        self._reconcile_last[zone] = issue
        self.reconcile_issues.append(issue)
        return issue

    # ---- 序列化 ----
    def to_dict(self) -> dict:
        return {'schema': SCHEMA, 'session_id': self.session_id,
                'seq': self.seq,
                'facts': [fact.to_dict() for fact in self.facts],
                'fuzzy_cards': [card.to_dict() for card in self.fuzzy.values()],
                'reconcile_issues': [dict(row) for row in self.reconcile_issues]}

    @classmethod
    def from_dict(cls, row: Mapping) -> 'ObservationLedger':
        data = dict(row or {})
        ledger = cls(session_id=str(data.get('session_id') or ''))
        ledger.seq = int(data.get('seq', 0) or 0)
        ledger.facts = [ObservationFact.from_dict(item)
                        for item in (data.get('facts') or ())]
        ledger.fuzzy = {card.card_id: card for card in (
            FuzzyCard.from_dict(item) for item in
            (data.get('fuzzy_cards') or ()))}
        ledger.reconcile_issues = [dict(item) for item in
                                   (data.get('reconcile_issues') or ())]
        return ledger


def target_line_observations(lines: Iterable[Mapping],
                             seat_anchors: Mapping[str, Any],
                             *, seq_start: int = 0) -> list[ObservationFact]:
    """把指向线检测结果转成“目标提示”事实。

    指向线本身只能证明“画面中某张牌/技能指向某个座位”，不证明使用者和
    牌名；因此这里只产出 ``target_hint``（actor 未知、card 未知、状态
    FUZZY），由上层与“当前回合/牌名/技能横幅”证据合并后再升级为
    ``use_card``/``skill`` 事实。座位用锚点（角色→坐标）最近距离归属。
    """
    def seat_of(point):
        best, distance = None, 1e9
        for seat, anchor in (seat_anchors or {}).items():
            seat_id = _clean_seat(seat)
            if seat_id is None:
                continue
            try:
                ax, ay = (float(anchor[0]), float(anchor[1]))
            except (TypeError, ValueError, IndexError):
                continue
            d = ((point[0] - ax) ** 2 + (point[1] - ay) ** 2) ** 0.5
            if d < distance:
                best, distance = seat_id, d
        return best, distance

    facts = []
    for index, line in enumerate(lines):
        if line.get('kind') not in (None, 'LINE'):
            continue
        start = line.get('from') or line.get('start')
        end = line.get('to') or line.get('end')
        if not start or not end:
            continue
        start_seat, start_distance = seat_of(start)
        end_seat, end_distance = seat_of(end)
        confidence = float(line.get('confidence') or 0.5) * 0.6
        if end_seat is None or end_distance > 140:
            continue
        # 起点在中央出牌区时，最近锚点可能恰好也是目标座位；这不代表
        # “自己指向自己”，起点座位只是弱猜测，不参与判定。
        start_guess = start_seat if start_seat != end_seat else None
        fact = ObservationFact(
            seq=seq_start + index + 1, kind='target_hint',
            actor_seat=None, target_seats=(end_seat,), status=FUZZY,
            confidence=round(confidence, 3),
            evidence=[Evidence(source=EVIDENCE_TARGET_LINE,
                               detail={'from': list(start), 'to': list(end),
                                       'length': line.get('length'),
                                       'start_seat_guess': start_guess,
                                       'start_distance': round(start_distance, 1),
                                       'end_distance': round(end_distance, 1)},
                               confidence=confidence)])
        facts.append(fact)
    return facts
