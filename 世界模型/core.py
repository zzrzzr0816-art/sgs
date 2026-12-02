from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Callable, Any
import copy
import hashlib
import json
import random
from .card_rules import CardRulesMixin
from .card_scope import TERMS
from .timing import canonical_timing
from . import phase_system

ROOT = Path(__file__).resolve().parents[1]


class RuleError(ValueError):
    pass


class UnsupportedRule(RuleError):
    pass


EQUIP_CATEGORIES = ('武器', '防具', '坐骑（-1）', '坐骑（+1）')


def _is_delayed_trick(name):
    """Delayed tricks come from the shared card model, never a local name list."""
    from .card_models import rule_for
    try:
        return bool(rule_for(name).get('delayed'))
    except (KeyError, ValueError):
        return False


class Zone(str, Enum):
    DRAW_PILE = 'DRAW_PILE'
    DISCARD_PILE = 'DISCARD_PILE'
    HAND = 'HAND'
    EQUIPMENT = 'EQUIPMENT'
    JUDGE = 'JUDGE'
    PROCESSING = 'PROCESSING'
    TABLE = 'TABLE'
    SPECIAL_ZONE = 'SPECIAL_ZONE'
    OUT_OF_GAME = 'OUT_OF_GAME'


@dataclass(frozen=True)
class Card:
    uid: str
    definition: str
    printed_name: str
    printed_suit: str | None
    printed_rank: int | None
    category: str


@dataclass
class CharacterInstance:
    template_id: str
    revision: int = 0
    marks: dict = field(default_factory=dict)
    skill_state: dict = field(default_factory=dict)
    acquired_skills: list = field(default_factory=list)
    disabled_skills: list = field(default_factory=list)
    gender_override: str | None = None


@dataclass
class PlayerEntity:
    player_id: str
    initial_position: int
    team: int
    hp: int
    max_hp: int
    armor: int = 0
    alive: bool = True
    chained: bool = False
    face_up: bool = True
    wine_bonus: int = 0
    normal_turns: int = 0
    character: CharacterInstance | None = None
    equipment_slots: dict = field(default_factory=dict)


@dataclass
class Event:
    event_id: str
    event_type: str
    source: str | None
    target: str | None
    parent_event: str | None
    stage: str
    payload: dict
    original: dict
    status: str = 'RESOLVING'
    cancelled: bool = False
    card: str | None = None
    skill: str | None = None


@dataclass
class Modifier:
    property: str
    value: Any
    operation: str = 'SET'
    player: str | None = None
    card: str | None = None
    contexts: tuple = ()
    zone: str | None = None
    expires: str = 'PERMANENT'
    priority: int = 0
    source_skill: str | None = None


@dataclass
class ResponseWindow:
    window_id: str
    source_event: str
    responder: str
    requested_response: str
    operation: str
    valid_responses: list[str]
    allow_skill: bool = True
    allow_pass: bool = True
    result: str | None = None
    chain_parent: str | None = None
    total_required: int = 1
    remaining_required: int = 1


class TriggerManager:
    """Registered handlers receive events; effects must call world primitives."""
    def __init__(self):
        self.handlers: dict[str, list] = {}

    def register(self, stage: str, skill_id: str, handler: Callable, priority=0, owner=None):
        stage=canonical_timing(stage)
        self.handlers.setdefault(stage, []).append((priority, skill_id, handler, owner))

    def dispatch(self, world, event):
        actor = world.turn_state['actor']
        explicit_order=event.payload.get('trigger_order')
        def order(item):
            priority, skill_id, _, owner = item
            if owner in world.seat_order and actor in world.seat_order:
                return (priority, (world.seat_order.index(owner)-world.seat_order.index(actor)) % 4, skill_id)
            if explicit_order and owner in explicit_order:
                return (priority,explicit_order.index(owner),skill_id)
            return (priority, 4, skill_id)
        handlers = [h for h in self.handlers.get(event.stage, [])
            if not hasattr(h[2],'applicable') or h[2].applicable(world,event)]
        if actor is None and not explicit_order and len({h[3] for h in handlers if h[3] is not None}) > 1:
            raise UnsupportedRule('Multi-owner simultaneous triggers outside a turn need explicit ordering rule')
        for _, skill_id, handler, owner in sorted(handlers, key=order):
            event.payload.setdefault('trigger_log', []).append({'stage': event.stage, 'skill_id': skill_id, 'owner': owner})
            handler(world, event)


class GameWorld(CardRulesMixin):
    """Shared event kernel. Rule coverage is explicit; incomplete skills fail closed.

    Public state is available for inspection. Only event primitives are supported
    mutation APIs; Python plugin authors remain trusted (not a security sandbox).
    """
    _FACTION_ROSTER = None
    PHASES = ('PREPARE', 'JUDGE', 'DRAW', 'PLAY', 'DISCARD', 'FINISH')
    PLAYER_ZONES = {Zone.HAND, Zone.EQUIPMENT, Zone.JUDGE, Zone.SPECIAL_ZONE}
    PROFILE = {
        'profile_id': 'wechat_miniprogram.2v2.user_confirmed_20261005',
        'initial_hands': [4, 4, 4, 5], 'normal_draw': 2,
        'first_normal_draw_p1': 1, 'teams': [0, 1, 1, 0],
        'teammate_hand_visibility':True,
        'evidence': 'user_confirmed', 'client_version': None,
    }

    def __init__(self, templates: list[str], seed=0, model_root=None, strict=True, card_rules=True,authoring=False):
        if len(templates) != 4:
            raise RuleError('Exactly four character templates required')
        self.model_root = Path(model_root or ROOT / '武将建模')
        self.templates = {}
        self.template_versions = {}
        from .runtime_compiler import load_character
        self.authoring=authoring
        self.players = {}
        for i, tid in enumerate(templates, 1):
            template=self.templates.get(tid) or load_character(self.model_root,tid,strict,authoring)
            self.templates[tid] = template
            from .runtime_compiler import digest
            self.template_versions[tid]=digest(template)
            if strict and template['execution_status'] != 'EXECUTABLE':
                raise UnsupportedRule(f'{tid}: character skills not executable; use strict=False only for kernel tests')
            stats = template['base_state']
            if not isinstance(stats['initial_hp'], int) or not isinstance(stats['max_hp'], int):
                raise UnsupportedRule(f'{tid}: missing HP facts')
            self.players[f'P{i}'] = PlayerEntity(f'P{i}', i, self.PROFILE['teams'][i-1],
                stats['initial_hp'], stats['max_hp'], stats['initial_armor'],
                character=CharacterInstance(tid))
        self.strict = strict
        self.card_rules = card_rules
        self.initial_templates = list(templates)
        self.seed = seed
        self.rng = random.Random(seed)
        catalog = json.loads((ROOT / '卡牌数据/golden_2v2.json').read_text(encoding='utf8'))
        definitions = {c['card_id']: c for c in catalog['cards']}
        self.card_definitions = definitions
        self.cards = {c['catalog_copy_id']: Card(c['catalog_copy_id'], c['card_id'],
            c['printed_name'], c['printed_suit'], c['printed_rank'],
            definitions[c['card_id']]['card_type']) for c in catalog['copies']}
        self.zones: dict[tuple, list[str]] = {(z.value, None, None): [] for z in Zone if z not in self.PLAYER_ZONES}
        for pid in self.players:
            for z in sorted(self.PLAYER_ZONES,key=lambda z:z.value):
                self.zones[(z.value, pid, None)] = []
        self.zones[(Zone.DRAW_PILE.value, None, None)] = list(self.cards)
        self.seat_order = list(self.players)
        self.match_state = {'started': False, 'ended': False, 'winner': None, 'coverage': 'KERNEL_ONLY' if not strict else 'FULL'}
        self.turn_state = {'actor': None, 'number': 0, 'extra': False}
        self.phase_state = {'phase': None, 'number': 0}
        self._last_phase = -1
        self.event_stack: list[Event] = []
        self.resolution_stack: list[dict] = []
        self.events: list[Event] = []
        self.modifiers: list[Modifier] = []
        self.turn_marks: dict[tuple, object] = {}
        self.usage_counter: dict[tuple, int] = {}
        self.rule_charges: dict[tuple[str, str], int] = {}
        self.triggers = TriggerManager()
        self.response_windows: list[ResponseWindow] = []
        self.commands: list[dict] = []
        self.pending_uses: dict[str, dict] = {}
        self.pending_skills: dict[str, dict] = {}
        self.pending_draws: dict[str, dict] = {}
        self.extra_turn_queue=[]
        self._normal_turn_anchor=None
        self.delayed_cards: dict[str,dict] = {}
        self.pending_chains = []
        self._native_skill_ids: set[str] = set()
        self._skill_choices: dict = {}
        self._agent_pending = None
        self._agent_interactive = False
        self._agent_rescue_passes = []
        from .standard_runtime import StandardRuntime
        self.standard_runtime = StandardRuntime()
        self._sequence = 0
        if card_rules:
            self.install_card_rules()
        if strict:
            self.match_state['coverage'] = 'RULE_SLICE'
            for owner in self.players:
                self.standard_runtime.install(self,owner)

    def _new(self, kind, source=None, target=None, payload=None, card=None, skill=None):
        self._sequence += 1
        data = copy.deepcopy(payload or {})
        # Setup has a declared seat ordering too; child gain events inherit it.
        if self.turn_state['actor'] is None and 'trigger_order' not in data:
            for parent in reversed(self.event_stack):
                if parent.payload.get('trigger_order'):
                    data['trigger_order']=list(parent.payload['trigger_order'])
                    data['trigger_order_basis']=parent.payload.get('trigger_order_basis')
                    break
        e = Event(f'E{self._sequence:06}', kind, source, target,
            self.event_stack[-1].event_id if self.event_stack else None,
            kind + '_CREATED', data, copy.deepcopy(data), card=card, skill=skill)
        self.events.append(e)
        self.event_stack.append(e)
        if skill:
            try:
                from .standard_runtime import mark_triggered
                mark_triggered(self, skill)
            except Exception:
                pass
        return e

    def _stage(self, e, stage):
        stage=canonical_timing(stage)
        e.stage = stage
        # Every timing is retained, even if a later hook changes the same event.
        e.payload.setdefault('timings', []).append(stage)
        self.triggers.dispatch(self, e)

    def _end(self, e):
        e.status = 'CANCELLED' if e.cancelled else 'RESOLVED'
        if not self.event_stack or self.event_stack[-1] is not e:
            raise RuleError('Unbalanced event stack')
        self.event_stack.pop()

    def zone_key(self, zone, owner=None, special=None):
        z = Zone(zone)
        if (z in self.PLAYER_ZONES) != (owner in self.players):
            raise RuleError('Player zone requires owner; global zone forbids owner')
        if special is not None and z != Zone.SPECIAL_ZONE:
            raise RuleError('Named subzones only allowed in SPECIAL_ZONE')
        return (z.value, owner, special)

    def locate(self, uid):
        hits = [k for k, values in self.zones.items() if uid in values]
        if len(hits) != 1:
            raise RuleError(f'Card must belong to exactly one zone: {uid}')
        return hits[0]

    def cards_in(self, owner, term):
        if term not in TERMS:
            raise UnsupportedRule(f'Ambiguous card scope: {term}')
        return self.cards_in_zones(owner,TERMS[term])

    def cards_in_zones(self,owner,zones):
        if owner not in self.players or not zones or len(set(zones))!=len(zones) or any(z not in self.PLAYER_ZONES for z in zones):
            raise RuleError('Explicit scope requires player and distinct personal zones')
        return [uid for zone in zones for key,values in self.zones.items() if key[1]==owner and key[0]==zone for uid in values]

    def scoped_cards(self,actor,scopes):
        result=[]
        for scope in scopes:
            owner=scope['owner']
            owners=[actor] if owner=='SELF' else list(self.seat_order) if owner=='ANY_PLAYER' else [owner]
            for player in owners:
                if not self.players[player].alive: continue
                for uid in self.cards_in_zones(player,scope['zones']):
                    if uid not in result: result.append(uid)
        return result

    def move_cards(self, uids, zone, owner=None, special=None, reason='effect', actor=None, top=False,source_skill=None,skill_event=None):
        if len(set(uids)) != len(uids):
            raise RuleError('Duplicate cards in move')
        dest = self.zone_key(zone, owner, special)
        sources = {uid: self.locate(uid) for uid in uids}
        e = self._new('CARD_MOVE', actor, owner, {'cards': list(uids), 'from': sources, 'to': dest, 'reason': reason,
            'source_skill':source_skill,'skill_event':skill_event},skill=source_skill)
        self._stage(e, 'BEFORE_CARD_MOVE')
        if not e.cancelled:
            self.zones.setdefault(dest, [])
            for uid in uids:
                self.zones[sources[uid]].remove(uid)
                if sources[uid][0]=='JUDGE' and dest[0]!='JUDGE':
                    self.delayed_cards.pop(uid,None)
                for p in self.players.values():
                    p.equipment_slots = {slot: c for slot, c in p.equipment_slots.items() if c != uid}
            if top:
                self.zones[dest][0:0] = uids
            else:
                self.zones[dest].extend(uids)
            self._stage(e, 'CARD_MOVE_APPLY')
            self._stage(e, 'AFTER_CARD_MOVE')
            if dest[0] == Zone.DISCARD_PILE.value and reason in ('use_cleanup', 'response_cleanup', 'use', 'play'):
                # “本回合因使用或打出进入弃牌堆的牌数”：随回合清理，参与快照/克隆。
                key = ('#world', '#used_or_responded_to_discard', 'turn')
                self.turn_marks[key] = self.turn_marks.get(key, 0) + len(uids)
        self._end(e)
        return e

    def draw(self, player, count, reason='effect', edge='TOP'):
        if not isinstance(count, int) or count < 0 or not self.players[player].alive:
            raise RuleError('Invalid draw')
        # “当你摸牌时，改为从牌堆底摸牌”一类替换方向规则。
        edge = self.standard_runtime.query(self, 'draw_edge', player, edge) or edge
        if edge not in ('TOP','BOTTOM'):raise RuleError('Invalid draw edge')
        e = self._new('DRAW', target=player, payload={'count': count,'reason':reason,'edge':edge})
        self._stage(e,'BEFORE_DRAW')
        self._stage(e, 'DRAW_MODIFY')
        state={'remaining':0 if e.cancelled else e.payload['count'],'drawn':[],'edge':edge,'dependencies':[]}
        return self._continue_draw(e,state)

    def pending_ids(self):
        return set(self.pending_draws)|set(self.pending_skills)|set(self.pending_uses)

    def continuation_ready(self,state):
        return not self.resolution_stack and not (set(state.get('dependencies',[])) & self.pending_ids())

    def _continue_draw(self,e,state):
        player=e.target;drawn=state['drawn']
        if not e.cancelled and self.players[player].alive:
            while state['remaining']:
                pile = self.zones[('DRAW_PILE', None, None)]
                if not pile:
                    if not self._ensure_deck(): break
                before=self.pending_ids()
                uid = pile[0 if state['edge']=='TOP' else -1]
                self.move_cards([uid], Zone.HAND, player, reason='draw')
                drawn.append(uid)
                state['remaining']-=1
                state['dependencies']=list(self.pending_ids()-before)
                if self.resolution_stack or state['dependencies']:
                    self.pending_draws[e.event_id]=state
                    e.payload['drawn']=list(drawn)
                    e.status='SUSPENDED';self.event_stack.pop()
                    return drawn
        e.payload['drawn'] = drawn
        self._stage(e, 'DRAW_END')
        self._end(e)
        return drawn

    def resume_draw(self,event_id):
        state=self.pending_draws.get(event_id)
        if state is None or not self.continuation_ready(state):raise RuleError('Draw not ready to resume')
        self.pending_draws.pop(event_id)
        e=next(e for e in self.events if e.event_id==event_id)
        self.event_stack.append(e)
        return self._continue_draw(e,state)

    def _ensure_deck(self):
        if self.zones[('DRAW_PILE',None,None)]: return True
        discard=list(self.zones[('DISCARD_PILE',None,None)])
        if not discard: return False
        shuffle=self._new('SHUFFLE',payload={'cards':discard})
        self.rng.shuffle(discard)
        self.move_cards(discard,Zone.DRAW_PILE,reason='reshuffle')
        shuffle.payload['order']=discard
        self._stage(shuffle,'SHUFFLE_END'); self._end(shuffle)
        return True

    def take_top_cards(self,count,reason='skill_view'):
        result=[]
        for _ in range(count):
            if not self._ensure_deck(): break
            uid=self.zones[('DRAW_PILE',None,None)][0]
            self.move_cards([uid],Zone.PROCESSING,reason=reason)
            result.append(uid)
        return result

    def start_match(self):
        if self.match_state['started']:
            raise RuleError('Match already started')
        e = self._new('MATCH_START',payload={'trigger_order':list(self.players),
            'trigger_order_basis':'SIMULATOR_INITIAL_SEAT_ORDER_PENDING_CLIENT_CONFIRMATION'})
        self.match_state['started'] = True
        self.rng.shuffle(self.zones[('DRAW_PILE', None, None)])
        for pid, count in zip(self.players, self.PROFILE['initial_hands']):
            self.draw(pid, count)
        self._stage(e, 'MATCH_START')
        self._end(e)

    def start_turn(self, player, extra=False):
        if not self.match_state['started'] or self.match_state['ended'] or not self.players[player].alive or self.turn_state['actor']:
            raise RuleError('Turn cannot start')
        while self.extra_turn_queue and not self.players[self.extra_turn_queue[0]['player']].alive:self.extra_turn_queue.pop(0)
        if self.extra_turn_queue:
            if not extra or self.extra_turn_queue[0]['player']!=player:raise RuleError('Queued extra turn has priority')
            self.extra_turn_queue.pop(0)
        if not extra:self._normal_turn_anchor=None
        e = self._new('TURN_START', source=player, payload={'extra': extra})
        self.turn_state.update(actor=player, number=self.turn_state['number']+1, extra=extra)
        self.turn_state['skip_phases']=[]
        self.turn_state['skipped']=False
        self._last_phase = -1
        profile=self.phase_profile(player)
        self.turn_state['phases']=list(profile['phases'])
        self.turn_state['phase_profile_id']=profile['profile_id']
        self.turn_state['phase_records']=phase_system.initial_records(
            profile['phases'],profile.get('declared_by_skill'),
            self.players[player].character.template_id)
        self.turn_state['skip_reasons']={}
        previous_round=max(p.normal_turns for p in self.players.values())
        if not extra:
            self.players[player].normal_turns += 1
        # Target-scoped durations measured from the affected player's next turn.
        self.modifiers=[m for m in self.modifiers
                        if not (m.expires=='TARGET_NEXT_TURN_START' and m.player==player)]
        e.payload['round_number']=max(p.normal_turns for p in self.players.values())
        if e.payload['round_number']>previous_round:
            self.modifiers=[m for m in self.modifiers if m.expires!='ROUND_END']
        # 可选的回合上限平局兜底：牌堆耗尽后弃牌堆无限洗回，救援牌会随之
        # 循环，双方都可能在“打掉体力 → 被桃救回”的循环里长期无法减员。
        # 默认关闭（`max_rounds` 为 None 时规则行为完全不变），由评测驱动
        # 显式设置上限；达到上限按平局结束（规范要求平局单列，不计入分母）。
        limit=getattr(self,'max_rounds',None)
        if isinstance(limit,int) and not isinstance(limit,bool) and limit>0 \
                and e.payload['round_number']>limit:
            self._end(e)
            end=self._new('MATCH_END',source=player,payload={'winner':None,'reason':'ROUND_LIMIT'})
            self.match_state.update(ended=True,winner=None)
            self._stage(end,'MATCH_END')
            self._end(end)
            return
        # Face-down is checked at turn entry, before any normal turn skills/phases.
        if not self.players[player].face_up:
            self.turn_over(player)
            self.turn_state['skipped']=True
            self._last_phase=len(self.PHASES)-1
            for phase in self.turn_state.get('phases',[]):
                self._mark_phase(phase,'SKIPPED',reason='TURN_SKIPPED',event_id=e.event_id)
            self._stage(e,'TURN_SKIPPED')
        else:
            self._stage(e, 'TURN_START')
        self._end(e)

    def turn_over(self, player, skill=None):
        if player not in self.players or not self.players[player].alive:
            raise RuleError('Turn over requires living player')
        e=self._new('TURN_OVER',target=player,payload={'old':self.players[player].face_up,
                                                     'new':not self.players[player].face_up},skill=skill)
        self._stage(e,'BEFORE_TURN_OVER')
        if not e.cancelled:
            self.players[player].face_up=e.payload['new']
            self._stage(e,'AFTER_TURN_OVER')
        self._end(e)
        return e.event_id

    # --- 阶段模型只读接口（角色模型声明，世界执行，算法只读） ---
    def phase_profile(self, player=None):
        pid = player or self.turn_state.get('actor')
        if pid is None:
            return phase_system.resolve(None)
        tid = self.players[pid].character.template_id
        template = self.templates.get(tid) or {}
        return phase_system.resolve(template.get('phase_profile'))

    def phase_plan(self, player=None):
        return list(self.phase_profile(player)['phases'])

    def next_phase(self):
        """Next declared phase of this turn after the last started one."""
        plan = self.turn_state.get('phases')
        if plan is None:
            plan = self.phase_plan()
        for phase in plan:
            if self.PHASES.index(phase) > self._last_phase:
                return phase
        return None

    def phase_status(self, phase, player=None):
        records = self.turn_state.get('phase_records')
        if isinstance(records, dict):
            return phase_system.status(records, phase)
        return 'PENDING' if phase in self.phase_plan(player) else 'NOT_PRESENT'

    def phase_present(self, phase):
        return self.phase_status(phase) != 'NOT_PRESENT'

    def _mark_phase(self, phase, status, **detail):
        records = self.turn_state.get('phase_records')
        if not isinstance(records, dict):
            return None
        return phase_system.mark(records, phase, status, **detail)

    def skip_phase(self, player, phase, skill=None, card=None):
        if player!=self.turn_state['actor'] or phase not in self.PHASES or self.PHASES.index(phase)<=self._last_phase:
            raise RuleError('Can only skip an upcoming phase of the current actor')
        e=self._new('PHASE_SKIP',target=player,payload={'phase':phase},skill=skill,card=card)
        self._stage(e,'PHASE_SKIP_REQUESTED')
        if not e.cancelled and phase not in self.turn_state['skip_phases']:
            self.turn_state['skip_phases'].append(phase)
            if self.turn_state.get('phase_records',{}).get(phase,{}).get('status')!='NOT_PRESENT':
                reason='CARD_EFFECT' if card else 'SKILL' if skill else 'RULE_SKIP'
                self.turn_state.setdefault('skip_reasons',{})[phase]={
                    'reason':reason,'skill':skill,'card':card,'event_id':e.event_id}
        self._end(e)
        return e.event_id

    def skip_current_phase(self, player, skill=None):
        """Skip the phase that is starting right now (no upcoming-phase index).

        The running PHASE_START event is cancelled so phase-owned automatic work
        (for example judgment resolution) does not happen, and the phase slot is
        cleared so the normal ADVANCE_PHASE action moves on. No card may be used
        afterwards in that phase.
        """
        phase=self.phase_state['phase']
        if player!=self.turn_state['actor'] or not phase:
            raise RuleError('Only the current actor may skip the running phase')
        e=self._new('PHASE_SKIP',target=player,payload={'phase':phase,'current':True},skill=skill)
        self._stage(e,'PHASE_SKIP_REQUESTED')
        if not e.cancelled:
            self.phase_state['phase']=None
            for event in reversed(self.event_stack):
                if event.event_type=='PHASE_START' and event.payload.get('phase')==phase:
                    event.cancelled=True
                    break
            self._mark_phase(phase,'SKIPPED',reason='SKILL' if skill else 'RULE_SKIP',
                             skill=skill,event_id=e.event_id)
            self._stage(e,'PHASE_SKIPPED')
        self._end(e)
        return e.event_id

    def start_phase(self, phase):
        if self.turn_state.get('skipped'):
            raise RuleError('Face-down turn was skipped; no phase may start')
        if phase not in self.PHASES or not self.turn_state['actor'] or self.phase_state['phase']:
            raise RuleError('Invalid phase entry')
        if self.PHASES.index(phase) <= self._last_phase:
            raise RuleError('Phase cannot repeat or move backwards')
        if phase not in self.turn_state.get('phases', self.PHASES):
            raise RuleError('Phase not declared by character phase profile: '+phase)
        if self.pending_uses or self.pending_skills or self.pending_draws or self.resolution_stack or self.pending_chains:
            raise RuleError('Pending resolution blocks phase advance')
        self._last_phase = self.PHASES.index(phase)
        e = self._new('PHASE_START', source=self.turn_state['actor'], payload={'phase': phase})
        self.phase_state.update(phase=phase, number=self.phase_state['number']+1)
        if phase in self.turn_state.get('skip_phases',[]):
            info=self.turn_state.get('skip_reasons',{}).get(phase,{})
            self._mark_phase(phase,'SKIPPED',reason=info.get('reason','RULE_SKIP'),
                skill=info.get('skill'),card=info.get('card'),event_id=e.event_id,
                skip_event_id=info.get('event_id'))
            self._stage(e,'PHASE_SKIPPED')
            self.phase_state['phase']=None
            self._end(e)
            return
        self._mark_phase(phase,'ACTIVE',event_id=e.event_id)
        self._stage(e, 'PHASE_START')
        self._stage(e, phase)
        if e.cancelled:
            self._mark_phase(phase,'CANCELLED',reason='PHASE_START_CANCELLED',event_id=e.event_id)
        if phase=='JUDGE' and not e.cancelled:
            self._resolve_delayed(self.turn_state['actor'])
        if phase == 'DRAW' and not e.cancelled and not e.payload.get('phase_draw_replaced'):
            p = self.players[self.turn_state['actor']]
            n = 1 if p.initial_position == 1 and p.normal_turns == 1 and not self.turn_state['extra'] else 2
            self.draw(p.player_id, n, reason='phase_draw')
        self._end(e)

    def end_phase(self):
        if not self.phase_state['phase']:
            raise RuleError('No phase')
        if self.pending_uses or self.pending_skills or self.pending_draws or self.resolution_stack or self.pending_chains:
            raise RuleError('Pending resolution blocks phase end')
        actor=self.turn_state['actor']
        if self.phase_state['phase']=='DISCARD' and self.players[actor].alive and self.hand_limit_count(actor)>self.hand_limit(actor):
            raise RuleError('Discard phase requires hand limit before ending')
        e = self._new('PHASE_END', source=self.turn_state['actor'], payload={'phase': self.phase_state['phase']})
        self._stage(e, 'PHASE_END')
        self._stage(e,'PHASE_END_'+self.phase_state['phase'])
        ended_phase=self.phase_state['phase']
        if self.phase_status(ended_phase)=='ACTIVE':
            self._mark_phase(ended_phase,'RESOLVED',event_id=e.event_id)
        if self.phase_state['phase']=='PLAY':
            # "本次出牌阶段使用的前X张牌不计入次数" charges are phase-scoped.
            self.clear_rule_charge(self.turn_state['actor'],'card_count_exempt')
        self.phase_state['phase'] = None
        self.modifiers = [m for m in self.modifiers if m.expires != 'PHASE_END']
        self._end(e)

    def end_turn(self):
        if self.pending_chains or self.pending_uses or self.pending_skills or self.pending_draws or self.resolution_stack:
            raise RuleError('Resolve pending events before ending turn')
        if not self.turn_state['actor'] or self.phase_state['phase']:
            raise RuleError('End active phase before ending turn')
        e = self._new('TURN_END', source=self.turn_state['actor'])
        if not self.turn_state.get('skipped'):
            self._stage(e, 'TURN_END')
        if self.pending_chains or self.pending_uses or self.pending_skills or self.pending_draws or self.resolution_stack:
            raise RuleError('Turn-end triggers must settle before temporary cleanup')
        # Only temporary settlement areas are swept. Persistent player zones,
        # deck and out-of-game cards have their own lifecycles.
        transient=[uid for key,cards in self.zones.items() if key[0] in ('PROCESSING','TABLE') for uid in cards]
        if transient:
            self._stage(e,'TURN_TRANSIENT_CLEANUP')
            self.move_cards(transient,Zone.DISCARD_PILE,reason='turn_transient_cleanup',actor=self.turn_state['actor'])
            if any(cards for key,cards in self.zones.items() if key[0] in ('PROCESSING','TABLE')):
                raise RuleError('Transient cleanup prevented without destination; cannot finish turn')
        if self.pending_chains or self.pending_uses or self.pending_skills or self.pending_draws or self.resolution_stack:
            raise RuleError('Cleanup-triggered resolution must settle before turn end')
        self.modifiers = [m for m in self.modifiers if m.expires != 'TURN_END']
        for phase in self.turn_state.get('phases',[]):
            if self.phase_status(phase)=='PENDING':
                self._mark_phase(phase,'CANCELLED',reason='TURN_ENDED',event_id=e.event_id)
        self.turn_marks = {}
        actor=self.turn_state['actor']
        if not self.turn_state.get('extra'):self._normal_turn_anchor=actor
        if self.players[actor].wine_bonus:
            self._wine_state(actor,0)
        self.turn_state['actor'] = None
        self._end(e)

    def next_player(self, player):
        i = self.seat_order.index(player)
        for step in range(1, 5):
            candidate = self.seat_order[(i+step) % 4]
            if self.players[candidate].alive:
                return candidate
        return None

    def read_mark(self, player, skill, counter):
        return self.turn_marks.get((player, skill, counter), 0)

    def write_mark(self, player, skill, counter, value):
        if player not in self.players:
            raise RuleError('Mark owner must be a player')
        self.turn_marks[(player, skill, counter)] = value
        return value

    def rule_charge(self, player, prop):
        """Remaining consumable exemptions for one player and rule property."""
        value = self.rule_charges.get((player, prop), 0)
        return value if type(value) is int and value > 0 else 0

    def grant_rule_charge(self, player, prop, count):
        if player not in self.players or type(count) is not int or count < 0:
            raise RuleError('Invalid rule charge')
        self.rule_charges[(player, prop)] = self.rule_charge(player, prop) + count

    def consume_rule_charge(self, player, prop):
        """Spend one charge; returns whether an exemption actually applied."""
        remaining = self.rule_charge(player, prop)
        if not remaining:
            return False
        if remaining == 1:
            self.rule_charges.pop((player, prop), None)
        else:
            self.rule_charges[(player, prop)] = remaining - 1
        return True

    def clear_rule_charge(self, player, prop):
        self.rule_charges.pop((player, prop), None)

    def add_modifier(self, **kwargs):
        m = Modifier(**kwargs)
        if m.operation not in ('SET', 'ADD') or m.expires not in ('PERMANENT', 'TURN_END', 'PHASE_END','ROUND_END','NEXT_MATCHING_EVENT','TARGET_NEXT_TURN_START'):
            raise RuleError('Unknown modifier operation/duration')
        e = self._new('MODIFIER_ADD', payload=asdict(m), skill=m.source_skill)
        self.modifiers.append(m)
        self._stage(e, 'MODIFIER_ADDED')
        self._end(e)

    def effective(self, uid, prop, player=None, context='use'):
        c = self.cards[uid]
        base = {'rank': c.printed_rank, 'suit': c.printed_suit, 'name': c.printed_name, 'category': c.category}
        if prop == 'color':
            suit = self.effective(uid, 'suit', player, context)
            return 'red' if suit in ('heart', 'diamond') else 'black' if suit in ('spade', 'club') else None
        value = base[prop]
        zone = self.locate(uid)[0]
        if prop=='name' and zone=='JUDGE' and uid in self.delayed_cards:
            value=self.delayed_cards[uid]['name']
        for m in sorted(self.modifiers, key=lambda m: m.priority):
            if m.property != prop or (m.card and m.card != uid) or (m.player and m.player != player) or (m.zone and m.zone != zone) or (m.contexts and context not in m.contexts):
                continue
            value = m.value if m.operation == 'SET' else value + m.value
        if prop=='suit' and player in self.players:
            value=self.standard_runtime.card_property(self,player,uid,prop,value,context)
        return value

    def _numeric_rule(self, prop, value, player, target=None,provenance=None):
        overrides = getattr(self, '_numeric_overrides', None)
        if overrides:
            key = (player, prop)
            if key in overrides:
                return overrides[key]
        value = self.standard_runtime.query(self,prop,player,value,provenance)
        if self.card_rules and prop=='slash_limit' and self.weapon_name(player)=='诸葛连弩':
            old=value; value=None
            if provenance is not None:
                provenance.append({'rule':prop,'operation':'SET','value':None,'before':old,'after':value,
                    'source_skill':None,'source_card':self.players[player].equipment_slots['weapon'],
                    'owner':player,'source_kind':'EQUIPMENT'})
        for m in sorted(self.modifiers, key=lambda m: m.priority):
            if m.property == prop and (not m.player or m.player == player) and (not m.card or m.card == target):
                old=value
                value = m.value if m.operation == 'SET' else None if value is None else value + m.value
                if provenance is not None:
                    provenance.append({'rule':prop,'operation':m.operation,'value':m.value,'before':old,'after':value,
                        'source_skill':m.source_skill,'owner':m.player,'source_kind':'MODIFIER'})
        return value

    def distance(self, source, target):
        alive = [p for p in self.seat_order if self.players[p].alive]
        if source not in alive or target not in alive:
            raise RuleError('Distance needs living players')
        if source == target:
            return 0
        gap = abs(alive.index(source)-alive.index(target))
        value = min(gap, len(alive)-gap)
        for pid, slot, delta in ((source, 'offensive_mount', -1), (target, 'defensive_mount', 1)):
            if slot in self.players[pid].equipment_slots:
                value += delta
        return max(1,self.standard_runtime.incoming_distance(self,source,target,
            self.standard_runtime.target_distance(self,source,target,self._numeric_rule('distance',value,source,target))))

    def _rule_suits(self, prop, player):
        return set(self.standard_runtime.query(self, prop, player, []) or [])

    def gender_of(self, player):
        """当前性别：技能可以用“视为”覆盖模板基础性别。"""
        if player not in self.players:
            return None
        character = self.players[player].character
        if character and character.gender_override:
            return character.gender_override
        template = self.templates.get(character.template_id) if character else None
        return template['base_state'].get('gender') if template else None

    def template_for_skill(self, skill_id, default=None):
        """包含该技能的已加载模板；授予技能时用于定位技能的来源武将。"""
        for tid, template in self.templates.items():
            if any(s['skill_id'] == skill_id for s in template['skills']):
                return tid
        return default

    def slash_reach_ok(self, player, target, view=None):
        """杀 的目标距离判定：攻击范围，或技能允许的“点数距离”。"""
        view = view or {}
        if view.get('distance_unlimited') or self.standard_runtime.query(self, 'slash_distance_unlimited', player, False):
            return True
        # “你对拥有某标记的角色使用牌没有距离限制”：按目标返回的豁免列表。
        against = self.standard_runtime.query(self, 'slash_distance_unlimited_against', player, []) or []
        if target in against:
            return True
        if view.get('suit') in self._rule_suits('slash_distance_unlimited_suits', player):
            return True
        limit = self.attack_range(player)
        for m in self.modifiers:
            if m.property == 'slash_rank_distance' and m.player in (None, player) \
                    and isinstance(m.value, dict):
                if (view.get('rank') or 0) > (m.value.get('min_rank') or 0):
                    return True
        rank_reach = any(m.property == 'slash_rank_distance' and m.player in (None, player) and m.value
                         for m in self.modifiers)
        if rank_reach or self.standard_runtime.query(self, 'slash_rank_distance', player, False):
            limit = max(limit, view.get('rank') or 0)
        return self.distance(player, target) <= limit

    def attack_range(self, player):
        uid = self.players[player].equipment_slots.get('weapon')
        ranges = {'诸葛连弩': 1, '雌雄双股剑': 2, '青釭剑': 2, '寒冰剑': 2, '古锭刀': 2,
            '青龙偃月刀': 3, '丈八蛇矛': 3, '贯石斧': 3, '朱雀羽扇': 4, '方天画戟': 4, '麒麟弓': 5}
        if uid and self.cards[uid].printed_name not in ranges:
            raise UnsupportedRule('Weapon range not configured')
        return self._numeric_rule('attack_range', ranges[self.cards[uid].printed_name] if uid else 1, player)

    def hand_limit(self, player):
        value = self._numeric_rule('hand_limit', self.players[player].hp, player)
        for pid in self.players:
            if pid != player:
                value += self.standard_runtime.query(self, 'other_hand_limit_modifier', pid, 0)
        return max(0, value)

    def hand_limit_count(self, player):
        """计入弃牌判定的手牌数；“不计入手牌上限”的类别与单张牌在此排除。"""
        cards = self.cards_in(player, '手牌')
        exempt = set(self.standard_runtime.query(
            self, 'hand_limit_exempt_categories', player, []) or [])
        if exempt:
            cards = [uid for uid in cards
                     if self.effective(uid, 'category', player) not in exempt]
        exempt_cards = set(self.standard_runtime.query(
            self, 'hand_limit_exempt_cards', player, []) or [])
        if exempt_cards:
            cards = [uid for uid in cards if uid not in exempt_cards]
        return len(cards)

    def material_buckets(self, player, subcards):
        """转化材料的类别归类：四种装备类别统一记为“装备牌”。"""
        buckets = set()
        for uid in subcards or []:
            category = self.effective(uid, 'category', player)
            buckets.add('装备牌' if category in EQUIP_CATEGORIES else category)
        return buckets

    def equip(self, player, uid):
        c = self.cards[uid]
        slot = {'武器': 'weapon', '防具': 'armor', '坐骑（-1）': 'offensive_mount',
                '坐骑（+1）': 'defensive_mount'}.get(c.category)
        if slot is None or self.locate(uid) not in (('HAND', player, None), ('PROCESSING', None, None)):
            raise RuleError('Not an equippable card owned/used by player')
        if slot in self.disabled_slots(player):
            raise RuleError('Equipment slot is abolished')
        e = self._new('EQUIP', target=player, card=uid, payload={'slot': slot})
        self._stage(e, 'BEFORE_EQUIP')
        if not e.cancelled:
            old = self.players[player].equipment_slots.get(slot)
            if old:
                self.move_cards([old], Zone.DISCARD_PILE, reason='equipment_replace')
            self.move_cards([uid], Zone.EQUIPMENT, player, reason='equip')
            self.players[player].equipment_slots[slot] = uid
            self._stage(e, 'AFTER_EQUIP')
        self._end(e)

    def judge(self, player, retain=False, purpose=None):
        pile = self.zones[('DRAW_PILE', None, None)]
        if not pile:
            if not self._ensure_deck(): raise UnsupportedRule('No judgment card available in deck or discard')
        uid = pile[0]
        e = self._new('JUDGMENT', target=player, payload={'card': uid,'revealed_card':uid,'replacements':[],
            'purpose':copy.deepcopy(purpose or {'kind':'UNSPECIFIED'})},skill=(purpose or {}).get('source_skill'))
        self._stage(e,'JUDGMENT_BEGIN')
        self.move_cards([uid], Zone.PROCESSING, reason='judgment')
        e.payload['revealed_attributes']={prop:self.effective(uid,prop,player,'judgment') for prop in ('name','suit','rank','color','category')}
        self._stage(e,'JUDGMENT_REVEAL')
        self._stage(e, 'JUDGMENT_REPLACE')
        # Replacement handlers must move old/new cards through CARD_MOVE.
        uid = e.payload['card']
        e.payload['final_attributes']={prop:self.effective(uid,prop,player,'judgment') for prop in ('name','suit','rank','color','category')}
        e.payload['result'] = {prop: self.effective(uid, prop, player, 'judgment') for prop in ('suit', 'rank', 'color')}
        e.payload['result']['card']=uid
        self._stage(e, 'JUDGMENT_RESULT')
        if not retain and self.locate(uid)[0] == 'PROCESSING':
            self.move_cards([uid], Zone.DISCARD_PILE, reason='judgment_cleanup')
        self._stage(e, 'JUDGMENT_END')
        self._end(e)
        return e.payload['result']

    def replace_judgment_card(self, judgment, actor, new, old_destination='DISCARD_PILE', skill=None):
        """Shared physical replacement: play material, move old card, update live judgment."""
        if judgment.event_type!='JUDGMENT' or judgment.stage!='JUDGMENT_REPLACE' or judgment not in self.event_stack:
            raise RuleError('Replacement requires the active judgment replacement node')
        old=judgment.payload['card']
        if actor not in self.players or not self.players[actor].alive or old_destination not in ('HAND','DISCARD_PILE'):
            raise RuleError('Invalid replacement actor or old-card destination')
        if new==old or new not in self.cards or self.locate(new)[:2] not in (('HAND',actor),('EQUIPMENT',actor)):
            raise RuleError('Replacement requires a distinct actor-owned material card')
        if self.locate(old)[0]!='PROCESSING': raise RuleError('Old judgment card no longer available')
        view=lambda uid: {prop:self.effective(uid,prop,judgment.target,'judgment')
                          for prop in ('name','suit','rank','color','category')}
        replacement=self._new('CARD_REPLACEMENT',actor,judgment.target,
            {'context':'JUDGMENT','judgment_event':judgment.event_id,'old_card':old,'new_card':new,
             'before':view(old),'old_destination':old_destination,'applied':False},skill=skill)
        self._stage(replacement,'BEFORE_CARD_REPLACEMENT')
        if replacement.cancelled:
            self._end(replacement); return replacement.event_id
        played=self._new('CARD_PLAY',actor,payload={'operation':'play_card','context':'judgment_replace',
            'name':self.effective(new,'name',actor,'response'),'card_view':self.card_view(new,actor),'subcards':[new]},card=new,skill=skill)
        self._stage(played,'PLAY_DECLARE')
        self.move_cards([new],'PROCESSING',reason='play_card',actor=actor,source_skill=skill)
        self._stage(played,'CARD_PLAYING')
        if judgment.payload['card']!=old or self.locate(old)[0]!='PROCESSING' or self.locate(new)[0]!='PROCESSING':
            raise RuleError('Replacement cards changed during play; settlement must be reconsidered')
        self.move_cards([old],old_destination,actor if old_destination=='HAND' else None,
                        reason='judgment_replaced',actor=actor,source_skill=skill)
        judgment.payload['card']=new
        replacement.payload.update(after=view(new),applied=True,new_destination='PROCESSING')
        judgment.payload['replacements'].append(replacement.event_id)
        self._stage(played,'PLAY_FINISHED'); self._end(played)
        self._stage(replacement,'CARD_REPLACEMENT_APPLY')
        self._stage(replacement,'AFTER_CARD_REPLACEMENT'); self._end(replacement)
        return replacement.event_id

    def virtual_card(self, name, subcards, suit=None, rank=None, cost_cards=(), color=None):
        from .card_models import rule_for
        try: template=rule_for(name)
        except KeyError: raise UnsupportedRule('Unknown virtual card name: '+name)
        explicit_color=color is not None
        if set(subcards) & set(cost_cards):
            raise RuleError('Discard cost must not silently become a virtual subcard')
        if any(uid not in self.cards for uid in (*subcards, *cost_cards)):
            raise RuleError('Unknown physical card')
        if rank is not None and not 1 <= rank <= 13:
            raise RuleError('Invalid virtual rank')
        if suit not in (None, 'spade', 'heart', 'club', 'diamond'):
            raise RuleError('Invalid virtual suit')
        if color not in (None, 'red', 'black'):
            raise RuleError('Invalid virtual color')
        if color is None and suit is not None:
            color = 'red' if suit in ('heart', 'diamond') else 'black'
        return {'name': name, 'category':template['category'], 'rule_ref':template['id'],
            'virtual_template_ref':template['virtual_template_id'],
            'subcards': list(subcards), 'suit': suit, 'rank': rank,
            'color': color, 'cost_cards': list(cost_cards), 'is_virtual': True,
            'suit_policy':'EXPLICIT' if suit is not None else 'NONE',
            'rank_policy':'EXPLICIT' if rank is not None else 'UNRESOLVED',
            'color_policy':'EXPLICIT' if explicit_color else 'SUIT_COLOR' if suit is not None else 'NONE'}

    def transformed_card(self,player,name,subcards,policy,context='use'):
        from .virtual_policy import attributes
        values=attributes(self,player,subcards,policy,context)
        card=self.virtual_card(name,subcards,**values)
        card.update(values)
        card.update(policy)
        return card

    def converted_card(self, player, name, subcards, category, source_skill, context='use'):
        if not subcards or len(subcards) != len(set(subcards)):
            raise RuleError('Conversion requires distinct material cards')
        for uid in subcards:
            if self.locate(uid) != ('HAND', player, None):
                raise RuleError('Conversion materials must be owner hand cards')
        colors = [self.effective(uid, 'color', player, context) for uid in subcards]
        if any(c not in ('red', 'black') for c in colors):
            raise UnsupportedRule('Colorless conversion material needs explicit rule')
        from .virtual_policy import DEFAULT_TRANSFORMATION
        result = self.transformed_card(player,name,subcards,DEFAULT_TRANSFORMATION,context)
        result.update(category=category, source_skill=source_skill,
            color_verification='user_confirmed_20261007', suit_verification='user_confirmed_20261007',
            rank_verification='pending', material_attribute_basis='effective_color_candidate_pending_confirmation')
        return result

    def zhangba_slash(self, player, subcards, context='use'):
        """Build the user-confirmed color/suit slice; rank remains unconfirmed.

        This constructor does not grant permission to use/respond and does not
        execute the weapon or armor effect.
        """
        if len(subcards) != 2 or len(set(subcards)) != 2:
            raise RuleError('Zhangba requires two different hand cards')
        return self.converted_card(player, '杀', subcards, '基本牌', '丈八蛇矛', context)

    def card_view(self, card, player):
        if isinstance(card, dict):
            if not card.get('is_virtual'):
                raise RuleError('Virtual card declaration required')
            return copy.deepcopy(card)
        return {prop: self.effective(card, prop, player) for prop in ('name', 'suit', 'rank', 'color', 'category')}

    def delayed_trick_immunity_skill(self, player):
        """Name of the skill that forbids delayed-trick targeting, if any."""
        p = self.players[player]
        for s in self.templates[p.character.template_id]['skills']:
            if s.get('kernel_constraints',{}).get('delayed_trick_target_prohibited') \
                    and s['skill_id'] not in p.character.disabled_skills:
                return s['name']
        return None

    def has_delayed_trick_immunity(self, player):
        return self.delayed_trick_immunity_skill(player) is not None or bool(
            self.standard_runtime.query(self, 'delayed_trick_target_prohibited', player, False))

    def disabled_slots(self, player):
        """被废除的装备栏/判定区：由技能规则按角色返回。"""
        return list(self.standard_runtime.query(self, 'disabled_equipment_slots', player, []) or [])

    def use_against_prohibited(self, source, target):
        """本回合被指定角色禁止使用牌指向的角色（如拒战）。"""
        forbidden = self.standard_runtime.query(self, 'use_against_prohibited', source, [])
        return target in list(forbidden or [])

    def target_allowed(self, source, target, card):
        view = self.card_view(card, source)
        if target != source and self.use_against_prohibited(source, target):
            return False
        if view['name'] in ('杀', '火杀', '雷杀'):
            # “本回合你不能对（满足条件）的角色使用【杀】”一类自我限制。
            restricted = self.standard_runtime.query(self, 'slash_target_hp_prohibited',
                                                     source, [])
            if target in list(restricted or []):
                return False
        prohibited = self.standard_runtime.query(self,'prohibited_names',target,[])
        if view['name'] in prohibited:
            return False
        if view['category'] == '锦囊牌' and _is_delayed_trick(view['name']) \
                and self.has_delayed_trick_immunity(target):
            return False
        if view['category'] == '锦囊牌' and view['color'] == 'black' \
                and bool(self.standard_runtime.query(self, 'black_trick_target_prohibited', target, False)):
            return False
        return True

    def validate_target(self, source, target, card):
        if not self.players[target].alive:
            raise RuleError('Dead target')
        e = self._new('TARGET', source, target, {'card_view': self.card_view(card, source)})
        self._stage(e, 'TARGET_VALIDATE')
        if not self.target_allowed(source, target, card):
            e.cancelled = True
            view = self.card_view(card, source)
            if view['category'] == '锦囊牌' and _is_delayed_trick(view['name']) \
                    and self.has_delayed_trick_immunity(target):
                e.payload['prohibited_by'] = self.delayed_trick_immunity_skill(target)
            elif view['category'] == '锦囊牌' and view['color'] == 'black' \
                    and bool(self.standard_runtime.query(self, 'black_trick_target_prohibited', target, False)):
                e.payload['prohibited_by'] = 'TARGET_PROHIBITION_RULE'
            else:
                e.payload['prohibited_by'] = 'TARGET_PROHIBITION_RULE'
            self._stage(e, 'TARGET_PROHIBITED')
        self._end(e)
        return not e.cancelled

    def black_slash_prevented(self, target, view, source=None):
        if self.card_rules:
            armor=self.armor_name(target,source)
            return (armor=='仁王盾' and view['color']=='black') or (armor=='藤甲' and view['name']=='杀')
        if source is not None and self.standard_runtime.query(self,'ignore_armor',source,False):
            return False
        armor = self.players[target].equipment_slots.get('armor')
        return bool(armor and self.cards[armor].printed_name == '仁王盾'
            and view['name'] in ('杀', '火杀', '雷杀') and view['color'] == 'black')

    def slash_target_limit(self,player,materials=()):
        base=3 if self.card_rules and self.weapon_name(player)=='方天画戟' and set(materials)==set(self.cards_in(player,'手牌')) else 1
        return base+self._numeric_rule('slash_extra_target_count',0,player)

    def use_card(self, *args, **kwargs):
        """安全包装：失败时回滚未关闭的事件栈，避免污染后续选择回放。"""
        depth = len(self.event_stack)
        try:
            return self._use_card(*args, **kwargs)
        except Exception:
            while len(self.event_stack) > depth:
                self.event_stack.pop()
            raise

    def _use_card(self, player, uid, targets, followup_id=None,weapon_options=None,borrow_id=None):
        """Shared card lifecycle; response/effect choices suspend in pending_uses."""
        borrowed=self.pending_uses.get(borrow_id,{}) if borrow_id else {}
        if borrow_id and (borrowed.get('stage')!='BORROW_CHILD' or borrowed.get('target')!=player or borrowed.get('authorized_slash')!=uid or targets!=[borrowed.get('borrow_victim')]):
            raise RuleError('Invalid borrowed slash permission')
        use_permission=getattr(self,'_active_skill_use_permission',None) or {}
        granted_physical=bool(not isinstance(uid,dict) and use_permission.get('owner')==player and use_permission.get('uid')==uid and use_permission.get('authorized_stage')=='SKILL_REQUEST')
        granted_virtual=bool(isinstance(uid,dict) and use_permission.get('owner')==player and use_permission.get('skill_id')==uid.get('source_skill') and
            use_permission.get('authorized_stage')=='SKILL_REQUEST' and use_permission.get('name')==uid.get('name'))
        ancestors={event.event_id for event in self.event_stack}
        parent_pending=bool((granted_physical or granted_virtual) and not (set(self.pending_uses)-ancestors))
        # 正在结算的牌（事件已在事件栈上）不是“挂起窗口”：它在
        # TARGET_EFFECT_END / CARD_USE_END 的触发里可以合法地衍生新的用牌
        # （例如伤害守卫把伤害转移出去）。如果把它算作挂起窗口，衍生用牌
        # 会被判非法，而原牌又没有任何续行动作，最终形成全局死锁。
        blocking_uses={event_id for event_id,state in self.pending_uses.items()
                       if event_id not in ancestors}
        # 同理：等待这张牌结算完才能继续的技能（dependencies 指向它）
        # 也不能阻塞这张牌自己的衍生用牌，否则技能与牌互相等待。
        blocking_skills={event_id for event_id,state in self.pending_skills.items()
                         if not (set(state.get('dependencies') or []) & ancestors)}
        if self.match_state['ended'] or self.resolution_stack or self.pending_chains or (blocking_uses and not borrowed and not parent_pending) or blocking_skills or self.pending_draws:
            raise RuleError('Resolve pending game windows before new use')
        authorized_stage=bool(isinstance(uid,dict) and use_permission.get('owner')==player and use_permission.get('skill_id')==uid.get('source_skill') and
            use_permission.get('authorized_stage')=='PHASE_START_'+str(self.phase_state['phase']) and self.turn_state['actor']==player)
        if not borrowed and not authorized_stage and not granted_physical and not granted_virtual and (self.turn_state['actor'] != player or self.phase_state['phase'] != 'PLAY'):
            raise RuleError('Active card use requires owner play phase')
        virtual = isinstance(uid, dict)
        materials = uid.get('subcards', []) if virtual else [uid]
        allowed_zones=uid.get('allowed_material_zones',['HAND']) if virtual else use_permission.get('allowed_material_zones',['HAND']) if granted_physical else ['HAND']
        if (not materials and not virtual) or any((self.locate(c)[1]!=player and not (
                granted_physical and self.locate(c)[0] in ('PROCESSING','TABLE'))) or
                self.locate(c)[0] not in allowed_zones for c in materials) or not self.players[player].alive:
            raise RuleError('Card not in living actor hand')
        view = self.card_view(uid, player)
        if (not virtual) and self.phase_state['phase'] == 'PLAY' \
                and self.turn_state['actor'] == player \
                and self.standard_runtime.query(self, 'use_requires_turn_gained', player, False) \
                and any(self.locate(c)[0] == 'HAND' and not self.card_gained_this_turn(player, c)
                        for c in materials):
            raise RuleError('Only hand cards gained this turn may be used or played in play phase')
        if any(m.property == 'card_use_prohibited' and m.player == player for m in self.modifiers):
            raise RuleError('Card use prohibited this turn')
        if materials and all(self.locate(c)[0] == 'HAND' for c in materials) and any(
                m.property == 'hand_card_use_prohibited' and m.player == player
                and self.modifier_effective(m) for m in self.modifiers):
            raise RuleError('Hand cards cannot be used or played this turn')
        if not self.card_operation_allowed(player,view,'USE',uid=uid):raise RuleError('Skill prohibits this card color/use')
        exempt_available=self.turn_card_use_exempt(player)>0
        free_use=bool(self.standard_runtime.query(self,'turn_use_free',player,False))
        if exempt_available or free_use:view['distance_unlimited']=True
        if (granted_physical or granted_virtual) and use_permission.get('ignore_distance'):view['distance_unlimited']=True
        name = view['name']
        if followup_id and self.card_rules and self.weapon_name(player)=='青龙偃月刀':
            view['distance_unlimited']=True
        if self.card_rules and (weapon_options or {}).get('fan'):
            if name!='杀' or self.weapon_name(player)!='朱雀羽扇': raise RuleError('Fan conversion requires ordinary slash and equipped fan')
            view['name']='火杀'; name='火杀'
        category = view.get('category')
        slash = name in ('杀', '火杀', '雷杀')
        declared_targets=use_permission.get('declared_targets') if granted_virtual else None
        declared_group=declared_targets is not None and list(targets)==list(declared_targets)
        if borrowed and not slash: raise RuleError('Borrowed sword requires slash')
        volley = name in ('万箭齐发','南蛮入侵','桃园结义','五谷丰登')
        equipment = category in ('武器', '防具', '坐骑（-1）', '坐骑（+1）')
        halberd=slash and self.card_rules and self.weapon_name(player)=='方天画戟' and set(materials)==set(self.cards_in(player,'手牌'))
        if slash and (not 1<=len(targets)<=(len(declared_targets) if declared_group else self.slash_target_limit(player,materials)) or len(set(targets))!=len(targets) or any(t not in self.players for t in targets)):
            raise RuleError('Slash requires distinct known targets within applicable count')
        if virtual and (uid.get('cost_cards') or equipment):
            raise UnsupportedRule('Virtual cost/equipment continuation missing')
        if not slash and name not in ('桃','酒', '决斗', '万箭齐发','过河拆桥','乐不思蜀') and not equipment and not (self.card_rules and name in self.TRICKS):
            raise UnsupportedRule(f'Card effect plugin missing: {name}')
        if volley:
            order=self.seat_order[self.seat_order.index(player):]+self.seat_order[:self.seat_order.index(player)]
            eligible = [p for p in order if (p != player or name in ('桃园结义','五谷丰登')) and self.players[p].alive and self.target_allowed(player,p,uid)]
            if targets and targets != eligible:
                raise RuleError('Volley targets must be all eligible other players in seat order')
            targets = eligible
        matching_overrides=[m for m in self.modifiers if m.property=='card_use_overrides' and m.player==player and
            (m.card is None or m.card in materials) and isinstance(m.value,dict)]
        if targets and all(any(m.value.get('target')==t and m.value.get('distance_unlimited') for m in matching_overrides) for t in targets):
            view['distance_unlimited']=True
        target_quota_exempt=bool(targets and all(any(m.value.get('target')==t and m.value.get('quota_unlimited') for m in matching_overrides) for t in targets))
        if name=='酒' and targets!=[player]:
            raise RuleError('Active wine must target self')
        if targets and any(m.property=='use_self_target_only' and m.player==player
                           and self.modifier_effective(m) for m in self.modifiers) \
                and any(t!=player for t in targets):
            raise RuleError('This turn your cards cannot target other characters')
        wine_key=(player,'wine','turn',self.turn_state['number'])
        permission=getattr(self,'_active_skill_use_permission',None) or {}
        quota_exempt=bool((granted_physical or virtual and permission.get('owner')==player and
            permission.get('skill_id')==uid.get('source_skill')) and permission.get('ignore_limit'))
        material_quota_exempt=target_quota_exempt or any(m.property=='card_quota_exempt' and m.player==player and m.value and m.card in materials and self.modifier_effective(m) for m in self.modifiers)
        material_count_exempt=any(m.property=='card_count_exempt' and m.player==player and m.value and m.card in materials and self.modifier_effective(m) for m in self.modifiers)
        if name=='酒' and not (quota_exempt or material_quota_exempt) and self.usage_counter.get(wine_key,0)>=1:
            raise RuleError('Active wine turn quota exhausted')
        if equipment:
            if targets:
                raise RuleError('Equipment has implicit self target')
        elif self.card_rules and name in self.TRICKS:
            self.validate_trick(player,name,targets,view)
        elif not volley and not slash and (len(targets) != 1 or targets[0] not in self.players or not self.players[targets[0]].alive):
            raise RuleError('Exactly one living target required')
        elif slash or name in ('决斗','过河拆桥','乐不思蜀'):
            if targets[0] == player:
                raise RuleError('Cannot target self')
            if slash and not self.slash_reach_ok(player, targets[0], view):
                raise RuleError('Out of attack range')
            if name=='过河拆桥' and not self.cards_in(targets[0],'区域内的牌'):
                raise RuleError('Dismantle target must have cards')
            if name=='乐不思蜀' and any(self.effective(c,'name',targets[0])=='乐不思蜀' for c in self.zones[('JUDGE',targets[0],None)]):
                raise RuleError('Duplicate delayed trick')
        elif name == '桃' and (targets != [player] or self.players[player].hp >= self.players[player].max_hp):
            raise RuleError('Active peach requires wounded self')
        key = (player, 'slash', 'phase', self.phase_state['number'])
        if slash and (not 1<=len(targets)<=(len(declared_targets) if declared_group else self.slash_target_limit(player,materials)) or len(set(targets))!=len(targets)):
            raise RuleError('Slash target count exceeds applicable rule')
        if slash:
            for target in targets:
                if target==player or not self.players[target].alive or not self.slash_reach_ok(player, target, view):
                    raise RuleError('Illegal slash target')
        # A prohibited initial target is an illegal declaration, not a paid use
        # cancelled later by a resolution trigger. Probes must reject it too.
        if not equipment and not volley and any(not self.target_allowed(player,t,uid) for t in targets):
            raise RuleError('Card target prohibited by skill/rule')
        followup=None
        if followup_id is not None:
            followup=next((e for e in self.events if e.event_id==followup_id),None)
            if not slash or not followup or followup.status!='RESOLVED' or not followup.payload.get('followup_available') or followup.payload.get('followup_source')!=player or targets!=[followup.payload.get('followup_target')]:
                raise RuleError('Invalid follow-up use permission')
            if not (self.standard_runtime.query(self,'slash_followup_on_dodge',player,False) or (self.card_rules and self.weapon_name(player)=='青龙偃月刀')):
                raise RuleError('Follow-up rule no longer enabled')
        usage_sources=[]
        slash_limit=self._numeric_rule('slash_limit',1,player,provenance=usage_sources)
        if slash and self.rule_charge(player,'slash_limit_unlimited'):
            self.consume_rule_charge(player,'slash_limit_unlimited')
            usage_sources.append({'rule':'slash_limit','operation':'SET','value':None,
                'before':slash_limit,'after':None,'source_skill':None,'owner':player,'source_kind':'RULE_CHARGE'})
            slash_limit=None
        if slash and view.get('suit') in self._rule_suits('slash_limit_unlimited_suits', player):
            # 花色规则：指定花色的杀不计入次数上限（如武神的红桃杀）。
            usage_sources.append({'rule':'slash_limit','operation':'SET','value':None,
                'before':slash_limit,'after':None,'source_skill':None,'owner':player,'source_kind':'SUIT_RULE'})
            slash_limit=None
        if slash:
            # “对其使用【杀】无次数限制”：按目标返回的豁免列表（如陷阵）。
            against=set(self.standard_runtime.query(self,'slash_limit_unlimited_against',player,[]) or [])
            if against and set(targets) <= against:
                usage_sources.append({'rule':'slash_limit','operation':'SET','value':None,
                    'before':slash_limit,'after':None,'source_skill':None,'owner':player,
                    'source_kind':'TARGET_RULE'})
                slash_limit=None
        if slash:
            # 材料类别规则：锦囊牌/装备牌转化的杀不计入次数（如怒斩）。
            exempt=set(self.standard_runtime.query(self,'slash_limit_unlimited_categories',player,[]) or [])
            if exempt and self.material_buckets(player, materials) & exempt:
                usage_sources.append({'rule':'slash_limit','operation':'SET','value':None,
                    'before':slash_limit,'after':None,'source_skill':None,
                    'owner':player,'source_kind':'MATERIAL_CATEGORY_RULE'})
                slash_limit=None
        quota_charge=False
        if not borrowed and followup_id is None:
            quota_charge=self.consume_rule_charge(player,'card_count_exempt')
        e = self._new('CARD_USE', player, payload={'name': name, 'targets': list(targets),
            'card_view': view, 'subcards': materials,'borrow_id':borrow_id}, card=None if virtual else uid,
            skill=uid.get('source_skill') if virtual else None)
        if granted_physical:e.payload['granted_by_skill']=use_permission['skill_id']
        if view.get('no_response'):
            # 技能声明的“不可被响应”（如妙剑三级的无中生有）。
            e.payload['no_response']=True
        # 记录创建瞬间已存在的挂起窗口：本张牌只能依赖“之后才出现”的子结算，
        # 不能把已经挂起的父技能/父牌记成自己的依赖，否则会形成
        # 牌等技能、技能等牌的循环等待。
        e.payload['pending_at_creation']=sorted(self.pending_ids())
        rank_count_exempt=slash and any(
            m.property=='slash_rank_count_exempt' and m.player in (None,player)
            and isinstance(m.value,dict)
            and (view.get('rank') or 0)>(m.value.get('min_rank') or 0)
            for m in self.modifiers)
        e.payload['usage_rule']={'counter':'slash','scope':'PHASE','limit':slash_limit,
            'base_limit':1,'modifiers':usage_sources,
            'ignore_limit':bool(borrowed or followup or quota_exempt or material_quota_exempt or rank_count_exempt),'count_increment':0 if quota_charge or borrowed or followup or material_count_exempt or rank_count_exempt or quota_exempt and (not granted_physical or use_permission.get('count_exempt')) else 1} if slash else None
        if free_use:
            # “此阶段你使用牌无次数和距离限制”（谦冲）。
            if slash:
                e.payload['usage_rule']['ignore_limit']=True
                e.payload['usage_rule']['count_increment']=0
        if exempt_available:
            # “本回合前X张牌无距离和次数限制且不可被响应”（诈降）。
            self.consume_card_use_exempt(player)
            e.payload['no_response']=True
            if slash:
                e.payload['usage_rule']['ignore_limit']=True
                e.payload['usage_rule']['count_increment']=0
        for stage in ('CARD_USE_DECLARE', 'CARD_USE_VALIDATE'):
            self._stage(e, stage)
        if slash:
            rule=e.payload['usage_rule']
            if rule['count_increment'] not in (0,1) or not isinstance(rule['ignore_limit'],bool) or (rule['limit'] is not None and (not isinstance(rule['limit'],int) or rule['limit']<0)):
                raise RuleError('Invalid slash usage rule')
            if not rule['ignore_limit'] and rule['limit'] is not None and self.usage_counter.get(key,0)>=rule['limit']:
                raise RuleError('Slash phase quota exhausted')
        self._stage(e,'TARGET_SELECT_BEGIN')
        view=e.payload['card_view']
        # Hooks may modify targets, so validate the final list before paying cost.
        targets = e.payload['targets']
        if (not volley and not slash and not (self.card_rules and name in self.TRICKS) and len(targets) != (0 if equipment else 1)) or any(t not in self.players or not self.players[t].alive for t in targets):
            raise UnsupportedRule('Modified target list requires explicit card target plugin')
        if slash:
            if not 1<=len(targets)<=(len(declared_targets) if declared_group else self.slash_target_limit(player,materials)) or len(set(targets))!=len(targets):
                raise RuleError('Modified slash target count exceeds applicable rule')
            for target in targets:
                if target==player or not self.slash_reach_ok(player, target, view):
                    raise RuleError('Modified slash target out of range')
        if self.card_rules and name in self.TRICKS:
            self.validate_trick(player,name,targets,view)
            if any(not self.validate_target(player,t,uid) for t in targets): e.cancelled=True
        elif not equipment and not volley:
            if (slash or name == '决斗') and targets[0] == player:
                raise RuleError('Modified target cannot be self')
            if slash and not self.slash_reach_ok(player, targets[0], view):
                raise RuleError('Modified target out of attack range')
            if any(not self.validate_target(player,t,uid) for t in targets):
                e.cancelled = True
        if e.cancelled:
            self._end(e)
            return e.event_id
        self._stage(e, 'CARD_USE_COST')
        self.move_cards(materials, Zone.PROCESSING, reason='use_card', actor=player)
        if slash:
            old=self.usage_counter.get(key,0); delta=e.payload['usage_rule']['count_increment']
            self.usage_counter[key]=old+delta
            count_event=self._new('COUNTER',player,payload={'counter':'slash','scope':'PHASE','old':old,'new':old+delta,'delta':delta,'use_id':e.event_id})
            self._stage(count_event,'COUNTER_CHANGED'); self._end(count_event)
        if followup is not None:
            followup.payload['followup_available']=False
            e.payload['usage_permission_source']=followup.event_id
        state={'phase':'CONFIRMED','target_index':0,'quota_exempt':quota_exempt or material_count_exempt,'dependencies':list(self.pending_ids())}
        if self.resolution_stack or self.pending_draws or self.pending_skills:
            self._suspend_declaration(e,state)
            return e.event_id
        return self._continue_declaration(e,state)

    def _suspend_declaration(self,e,state):
        created=set(e.payload.get('pending_at_creation') or [])
        ancestors={event.event_id for event in self.event_stack}
        # 依赖只能是“创建之后才出现”的挂起窗口（子结算），
        # 排除创建前就存在的父技能/父牌以及仍在栈上的祖先。
        state['dependencies']=list(self.pending_ids()-created-ancestors-{e.event_id})
        self.pending_uses[e.event_id]={'event':e.event_id,'window':None,'name':e.payload['name'],
            'source':e.source,'target':None,'declaration':state,'dependencies':state['dependencies']}
        e.status='SUSPENDED';self.event_stack.pop()

    def _continue_declaration(self,e,state):
        player=e.source;view=e.payload['card_view'];materials=e.payload['subcards'];name=e.payload['name']
        virtual=e.card is None;uid=view if virtual else e.card
        slash=name in ('杀','火杀','雷杀');equipment=view['category'] in ('武器','防具','坐骑（-1）','坐骑（+1）');volley=name in ('万箭齐发','南蛮入侵','桃园结义','五谷丰登')
        targets=e.payload['targets'];wine_key=(player,'wine','turn',self.turn_state['number'])
        for phase,stage,next_phase in [('CONFIRMED','CARD_USE_CONFIRMED','USING'),('USING','CARD_USING','TARGETS')]:
            if state['phase']==phase:
                before=self.pending_ids()
                self._stage(e,stage);state['phase']=next_phase
                if self.resolution_stack or self.pending_ids()-before:
                    self._suspend_declaration(e,state);return e.event_id
        while state['phase']=='TARGETS' and state['target_index']<len(targets):
            index=state['target_index'];target=targets[index]
            if 'target_event' not in state:
                t=self._new('TARGET',player,target,{'use_id':e.event_id,'card_view':view},None if virtual else uid)
                state.update(target_event=t.event_id,target_stage=0)
            else:
                t=next(t for t in self.events if t.event_id==state['target_event']);self.event_stack.append(t)
            stages=['TARGET_SELECTED','TARGET_SPECIFYING','TARGET_VALIDATE','BECOME_TARGET_CONFIRMING',
                    'TARGET_CONFIRMED','BECOME_TARGET','AFTER_TARGET_SPECIFIED','AFTER_BECOME_TARGET']
            while state['target_stage']<len(stages):
                n=state['target_stage'];old_target=t.target;before=self.pending_ids()
                self._stage(t,stages[n]);state['target_stage']=n+1
                if n==3 and old_target!=t.target:
                    if not self.players[t.target].alive or not self.target_allowed(player,t.target,view if virtual else uid):
                        raise RuleError('Illegal transferred target')
                    history=t.payload.setdefault('target_history',[]);history.append({'from':old_target,'to':t.target})
                    if len(history)>len(self.cards):raise UnsupportedRule('Target redirection cycle exceeds engine limit')
                    state['target_stage']=2
                if self.resolution_stack or self.pending_ids()-before:
                    t.status='SUSPENDED';self.event_stack.pop()
                    self._suspend_declaration(e,state);return e.event_id
            targets[index]=t.target
            if t.cancelled:e.payload['target_cancelled']=True
            e.payload.setdefault('target_flags',{})[t.target]={k:t.payload[k] for k in ('no_response','no_dodge','effect_nullified') if k in t.payload}
            self._end(t);state.pop('target_event');state.pop('target_stage');state['target_index']+=1
        state['phase']='RESOLVE'
        if slash:
            bonus=self.players[player].wine_bonus+e.payload.get('liegong_bonus',0)+int(view.get('damage_bonus',0) or 0)
            # 材料类别加成：装备牌转化的杀造成伤害+1（如怒斩）。
            material_bonus=self.standard_runtime.query(self,'slash_material_damage_bonus',player,[]) or []
            if material_bonus:
                buckets=self.material_buckets(player, materials)
                for bucket, amount in material_bonus:
                    if bucket in buckets:
                        bonus+=int(amount or 0)
            e.payload['damage_bonus']=bonus
            self._wine_state(player,0)
        self._stage(e, 'CARD_RESOLVE_BEGIN')
        if e.cancelled or e.payload.get('target_cancelled'):
            self._finish_use(e)
        elif equipment:
            self.equip(player, uid)
            self._finish_use(e)
        elif name == '桃':
            self.recover(player, 1+int(view.get('heal_bonus',0) or 0), source=player)
            self._finish_use(e)
        elif name=='酒':
            self.usage_counter[wine_key]=self.usage_counter.get(wine_key,0)+(0 if state['quota_exempt'] else 1)
            self._wine_state(player,1)
            self._finish_use(e)
        elif self.card_rules and name in self.TRICKS:
            self.begin_trick(e)
        elif self.card_rules and slash:
            self.begin_slash(e,targets)
        elif name=='乐不思蜀':
            if len(materials)!=1: raise UnsupportedRule('Delayed trick needs exactly one physical carrier in this slice')
            target=targets[0]
            self.delayed_cards[materials[0]]={'name':name,'source':player,'use_id':e.event_id}
            self.move_cards(materials,Zone.JUDGE,target,reason='delayed_trick')
            self._finish_use(e)
        elif name=='过河拆桥':
            target=targets[0]
            selection=self._new('CARD_SELECT',player,target,{'use_id':e.event_id,
                'candidates':self.cards_in(target,'区域内的牌'),'count':1})
            self._stage(selection,'CARD_SELECT_REQUIRED'); self._end(selection)
            self.pending_uses[e.event_id]={'event':e.event_id,'window':None,'name':name,
                'source':player,'target':target,'awaiting_card_selection':True,'remaining_targets':[]}
            e.status='SUSPENDED'; self.event_stack.pop()
        else:
            if volley:
                # Prohibited targets are excluded before response/effect, as Weimu
                # prevents selection rather than preventing damage afterwards.
                for p in self.seat_order:
                    if p != player and self.players[p].alive and p not in targets:
                        self.validate_target(player, p, uid)
                if not targets:
                    self._finish_use(e)
                    return e.event_id
            target = targets[0]
            self._stage(e, 'TARGET_EFFECT_BEGIN')
            if slash and self.black_slash_prevented(target, view,source=player):
                e.payload['prevented_by'] = '仁王盾'
                self._stage(e, 'CARD_EFFECT_PREVENTED')
                self._finish_use(e)
                return e.event_id
            flags=e.payload.get('target_flags',{}).get(target,{})
            if slash and flags.get('effect_nullified'):
                # A target-owned rule already declared this card has no effect
                # on that target. The card is still used; only its effect stops.
                self._stage(e, 'CARD_EFFECT_PREVENTED')
                self._finish_use(e)
                return e.event_id
            if slash and (flags.get('no_response') or flags.get('no_dodge')):
                nature={'火杀':'FIRE','雷杀':'THUNDER'}.get(name,'NORMAL')
                self.damage(player,target,amount=1+e.payload.get('damage_bonus',0),nature=nature,card=None if virtual else uid,
                    card_view=view,subcards=materials,card_use=e.event_id)
                if self.resolution_stack:
                    self.pending_uses[e.event_id]={'event':e.event_id,'window':None,'name':name,
                        'source':player,'target':target,'waiting_dying':True,'remaining_targets':[]}
                    e.status='SUSPENDED'; self.event_stack.pop()
                else:
                    self._finish_use(e)
                return e.event_id
            required=self._numeric_rule('slash_response_count' if slash else 'duel_response_count',1,player) if not volley else 1
            w = self.open_response(target, '闪' if slash or volley else '杀', 'use_card' if slash else 'play_card',total_required=required)
            self.pending_uses[e.event_id] = {'event': e.event_id, 'window': w.window_id,
                'name': name, 'source': player, 'target': target, 'duel_responder': target,
                'remaining_targets': targets[1:] if volley or slash else []}
            e.status = 'SUSPENDED'
            self.event_stack.pop()
        return e.event_id

    def _finish_use(self, e):
        pending=self.pending_uses.get(e.event_id,{})
        # 这张牌已经进入收尾阶段，它不是“等待结算的挂起窗口”。
        # 收尾阶段的技能触发可以合法地发起新的用牌（例如伤害守卫的转移），
        # 不能被自己这张牌的残留登记挡成非法动作，否则会出现
        # “所有玩家都没有合法动作、比赛又没有结束”的死锁。
        pending['finishing'] = True
        stages=['TARGET_EFFECT_END','CARD_RESOLVE_END','CARD_USE_END']
        first=pending.pop('finish_index',0)
        if first==0 and e.stage=='TARGET_EFFECT_END':first=1
        for i in range(first,len(stages)):
            before=self.pending_ids()
            self._stage(e,stages[i])
            dependencies=self.pending_ids()-before
            if self.resolution_stack or dependencies:
                pending.update(event=e.event_id,window=None,name=e.payload['name'],source=e.source,target=None,
                    continuation='FINISH',finish_index=i+1,dependencies=list(dependencies))
                self.pending_uses[e.event_id]=pending
                e.status='SUSPENDED';self.event_stack.pop();return
        remaining = [uid for uid in e.payload.get('subcards', []) if self.locate(uid)[0] == 'PROCESSING']
        if remaining:
            self.move_cards(remaining, Zone.DISCARD_PILE, reason='use_cleanup')
        self.pending_uses.pop(e.event_id, None)
        self._end(e)
        if e.payload.get('borrow_id'): self.finish_borrowed(e.payload['borrow_id'])

    def respond(self, window_id, uid=None):
        window=next((w for w in self.response_windows if w.window_id==window_id),None)
        if uid is not None and window and not self.response_allowed(window,self.card_view(uid,window.responder)):
            raise RuleError('Skill prohibits this response')
        if uid is not None and window and not self.card_operation_allowed(window.responder,self.card_view(uid,window.responder),'USE' if window.operation=='use_card' else 'PLAY','RESPONSE',uid=uid):
            raise RuleError('Skill prohibits this card color/response')
        if self.card_rules and self.respond_catalog(window_id,uid):
            return
        matches = [w for w in self.response_windows if w.window_id == window_id]
        if len(matches) != 1 or matches[0].result is not None:
            raise RuleError('Unknown or closed response window')
        w = matches[0]
        pending = next((r for r in self.pending_uses.values() if r['window'] == window_id), None)
        if pending is None:
            raise UnsupportedRule('Response continuation plugin missing')
        virtual=isinstance(uid,dict)
        materials=uid.get('subcards',[]) if virtual else [uid] if uid is not None else []
        view=self.card_view(uid,w.responder) if uid is not None else None
        zones=uid.get('allowed_material_zones',['HAND']) if virtual else ['HAND']
        if uid is not None and (not self.response_matches(view['name'],w.requested_response)
                or any(self.locate(c)[1]!=w.responder or self.locate(c)[0] not in zones for c in materials)
                ):
            raise RuleError('Illegal response card')
        if (not virtual) and self.phase_state['phase'] == 'PLAY' \
                and self.turn_state['actor'] == w.responder \
                and self.standard_runtime.query(self, 'use_requires_turn_gained', w.responder, False) \
                and any(self.locate(c)[0] == 'HAND' and not self.card_gained_this_turn(w.responder, c)
                        for c in materials):
            raise RuleError('Only hand cards gained this turn may be used or played in play phase')
        if uid is not None and materials and all(self.locate(c)[0] == 'HAND' for c in materials) and any(
                m.property == 'hand_card_use_prohibited' and m.player == w.responder
                and self.modifier_effective(m) for m in self.modifiers):
            raise RuleError('Hand cards cannot be used or played this turn')
        if uid is None and not w.allow_pass:
            raise RuleError('Pass forbidden')
        parent = next(e for e in self.events if e.event_id == pending['event'])
        self.event_stack.append(parent)
        parent.status = 'RESOLVING'
        response_payload={'window_id':window_id,'operation':w.operation}
        if uid is not None:
            response_payload.update(name=view['name'],card_view=view,subcards=materials)
        e = self._new('CARD_RESPONSE', w.responder, payload=response_payload, card=None if virtual else uid,
            skill=uid.get('source_skill') if virtual else None)
        self._response_lifecycle(parent,pending,w,uid,e,catalog=False)

    def _response_lifecycle(self,parent,pending,window,uid,response,catalog,state=None):
        if state is None:
            steps=['BEFORE_RESPONSE']
            if uid is not None:
                steps+=['CARD_USE_DECLARE' if window.operation=='use_card' else 'PLAY_DECLARE']
                if window.operation=='use_card':steps+=['CARD_USE_VALIDATE','CARD_USE_COST']
                steps+=['MOVE_MATERIAL']
                if window.operation=='use_card':steps+=['CARD_USE_CONFIRMED']
                steps+=['CARD_USING' if window.operation=='use_card' else 'CARD_PLAYING']
                if window.operation=='use_card':steps+=['CARD_RESOLVE_BEGIN','CARD_RESOLVE_END']
                steps+=['CARD_USE_END' if window.operation=='use_card' else 'PLAY_FINISHED','CLEANUP_MATERIAL']
            steps+=['RESPONSE_WINDOW_CLOSE','AFTER_RESPONSE']
            state={'response':response.event_id,'window':window.window_id,'uid':uid,'catalog':catalog,
                'steps':steps,'index':0,'previous_window':pending.get('window')}
        materials=response.payload.get('subcards',[])
        while state['index']<len(state['steps']):
            step=state['steps'][state['index']];before=self.pending_ids()
            if step=='MOVE_MATERIAL':self.move_cards(materials,'PROCESSING',reason=window.operation,actor=window.responder)
            elif step=='CLEANUP_MATERIAL':self.move_cards([c for c in materials if self.locate(c)[0]=='PROCESSING'],'DISCARD_PILE',reason='response_cleanup')
            else:
                if step=='RESPONSE_WINDOW_CLOSE':window.result=uid if uid is not None else 'PASS'
                self._stage(response,step)
            state['index']+=1
            deps=self.pending_ids()-before
            if self.resolution_stack or deps:
                pending.update(response_flow=state,continuation='RESPONSE',dependencies=list(deps),window=None)
                response.status='SUSPENDED';self.event_stack.pop();parent.status='SUSPENDED';self.event_stack.pop();return
        self._end(response)
        if response.cancelled and uid is not None:
            response.payload['invalidated']=True;window.result='INVALIDATED';uid=None
        pending['window']=state['previous_window'];pending.pop('response_flow',None);pending.pop('continuation',None);pending.pop('dependencies',None)
        if pending['name']=='决斗' and any(not self.players[p].alive for p in (pending['source'],pending['target'])):
            if catalog:self.next_trick_target(parent)
            else:self._continue_use(parent)
        elif catalog:self._after_catalog_response(parent,pending,window,uid,response)
        else:self._after_basic_response(parent,pending,window,uid,response)

    def _after_basic_response(self,parent,pending,w,uid,response):
        window_id=w.window_id
        if uid is not None and w.remaining_required>1:
            nxt=self.open_response(w.responder,w.requested_response,w.operation,chain_parent=window_id,
                total_required=w.total_required,remaining_required=w.remaining_required-1)
            pending['window']=nxt.window_id
            parent.status='SUSPENDED'; self.event_stack.pop()
            return
        forced_hit=False
        if self.card_rules and uid is not None and pending['name'] in ('杀','火杀','雷杀') and self.weapon_name(pending['source'])=='贯石斧':
            forced_hit=self.axe_choice(parent,pending)
        if pending['name'] == '决斗' and uid is not None:
            other = pending['source'] if w.responder == pending['target'] else pending['target']
            required=self._numeric_rule('duel_response_count',1,w.responder)
            nxt = self.open_response(other, '杀', 'play_card', chain_parent=window_id,total_required=required)
            pending['window'] = nxt.window_id
            pending['duel_responder'] = other
            parent.status = 'SUSPENDED'
            self.event_stack.pop()
        else:
            if uid is not None and not forced_hit and pending['name'] in ('杀','火杀','雷杀'):
                self._stage(parent,'SLASH_DODGED')
                if (self.standard_runtime.query(self,'slash_followup_on_dodge',pending['source'],False) or (self.card_rules and self.weapon_name(pending['source'])=='青龙偃月刀')):
                    parent.payload['followup_target']=pending['target']
                    parent.payload['followup_source']=pending['source']
                    parent.payload['followup_available']=True
            if uid is None or forced_hit:
                source = pending['source']
                target = pending['target']
                nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(pending['name'], 'NORMAL')
                if pending['name'] == '决斗':
                    target = w.responder
                    source = pending['source'] if target == pending['target'] else pending['target']
                    parent.payload.update(duel_winner=source,duel_loser=target)
                self.damage(source, target, amount=1+parent.payload.get('damage_bonus',0),nature=nature, card=parent.card,
                    card_view=parent.payload['card_view'],subcards=parent.payload['subcards'],card_use=parent.event_id)
            if self.resolution_stack:
                parent.status = 'SUSPENDED'
                pending['window'] = None
                pending['waiting_dying'] = True
                self.event_stack.pop()
            else:
                self._continue_use(parent)

    def _continue_use(self, parent):
        if self.card_rules and self.pending_chains:
            self.continue_chains()
            if self.resolution_stack:
                self.pending_uses[parent.event_id]['waiting_dying']=True
                self.pending_uses[parent.event_id]['window']=None
                self.suspend_trick(parent); return
        if self.card_rules and self.pending_uses[parent.event_id].get('catalog'):
            return self.next_trick_target(parent)
        if self.card_rules and self.pending_uses[parent.event_id]['name'] in ('杀','火杀','雷杀'):
            return self.next_slash_target(parent)
        pending = self.pending_uses[parent.event_id]
        remaining = pending.get('remaining_targets', [])
        self._stage(parent, 'TARGET_EFFECT_END')
        while remaining and not self.players[remaining[0]].alive:
            remaining.pop(0)
        if pending['name'] in ('万箭齐发','杀','火杀','雷杀') and remaining and not self.match_state['ended']:
            target = remaining.pop(0)
            pending['target'] = target
            self._stage(parent, 'TARGET_EFFECT_BEGIN')
            if pending['name'] in ('杀','火杀','雷杀') and self.black_slash_prevented(target,parent.payload['card_view'],pending['source']):
                self._continue_use(parent); return
            window = self.open_response(target, '闪', 'use_card' if pending['name'] in ('杀','火杀','雷杀') else 'play_card',total_required=self.standard_runtime.query(self,'slash_response_count',pending['source'],1) if pending['name'] in ('杀','火杀','雷杀') else 1)
            pending['window'] = window.window_id
            pending.pop('waiting_dying', None)
            parent.status = 'SUSPENDED'
            self.event_stack.pop()
        else:
            self._finish_use(parent)

    def select_effect_card(self,player,use_id,uid):
        if self.card_rules and self.pending_uses.get(use_id,{}).get('catalog'):
            return self.choose_trick_card(player,use_id,uid)
        pending=self.pending_uses.get(use_id)
        if not pending or not pending.get('awaiting_card_selection') or pending['source']!=player:
            raise RuleError('No matching card-selection window')
        if uid not in self.cards_in(pending['target'],'区域内的牌'): raise RuleError('Illegal selected card')
        parent=next(e for e in self.events if e.event_id==use_id)
        self.event_stack.append(parent)
        self._stage(parent,'TARGET_EFFECT_BEGIN')
        self.move_cards([uid],Zone.DISCARD_PILE,reason='discard',actor=player)
        self._finish_use(parent)

    def _resolve_delayed(self,player):
        if self.card_rules:
            return self.begin_delayed(player)
        for uid in reversed(list(self.zones[('JUDGE',player,None)])):
            if self.locate(uid)!=('JUDGE',player,None): continue
            name=self.effective(uid,'name',player)
            if name!='乐不思蜀': raise UnsupportedRule(f'Delayed trick executor missing: {name}')
            e=self._new('DELAYED_TRICK',target=player,payload={'name':name},card=uid)
            self._stage(e,'DELAYED_TRICK_BEGIN')
            result=self.judge(player,purpose={'kind':'DELAYED_TRICK','name':name,'condition':{'suit_not':'heart'}})
            if result['suit']!='heart':
                self.skip_phase(player,'PLAY',card=name)
            if self.locate(uid)==('JUDGE',player,None):
                self.move_cards([uid],Zone.DISCARD_PILE,reason='delayed_cleanup')
            self.delayed_cards.pop(uid,None)
            self._stage(e,'DELAYED_TRICK_END'); self._end(e)

    def resume_use(self, use_id):
        if self.resolution_stack or use_id not in self.pending_uses:
            raise RuleError('Use not ready to resume')
        pending=self.pending_uses[use_id]
        if not self.continuation_ready(pending):raise RuleError('Child resolution still pending')
        if not (pending.get('waiting_dying') or pending.get('declaration') or pending.get('continuation')):
            raise RuleError('Use not ready to resume')
        parent = next(e for e in self.events if e.event_id == use_id)
        self.event_stack.append(parent)
        if pending.get('declaration'):
            state=pending['declaration'];self.pending_uses.pop(use_id)
            self._continue_declaration(parent,state)
        elif pending.get('continuation')=='RESPONSE':
            state=pending['response_flow'];response=next(e for e in self.events if e.event_id==state['response'])
            window=next(w for w in self.response_windows if w.window_id==state['window'])
            self.event_stack.append(response)
            self._response_lifecycle(parent,pending,window,state['uid'],response,state['catalog'],state)
        elif pending.get('continuation')=='TRICK_NEXT':
            pending.pop('continuation');self.next_trick_target(parent)
        elif pending.get('continuation')=='FINISH':
            self._finish_use(parent)
        else:self._continue_use(parent)

    def swap_seats(self, a, b, skill=None):
        if a not in self.players or b not in self.players:
            raise RuleError('Unknown seat player')
        e = self._new('SEAT_SWAP', a, b, {'before':list(self.seat_order)}, skill=skill)
        i, j = self.seat_order.index(a), self.seat_order.index(b)
        self.seat_order[i], self.seat_order[j] = self.seat_order[j], self.seat_order[i]
        e.payload['after']=list(self.seat_order)
        self._stage(e, 'SEAT_CHANGED')
        self._end(e)

    def swap_hands(self, a, b, skill=None):
        """Exchange two players' hand cards as one declared operation.

        Both moves share one event so a trigger sees a single simultaneous
        exchange instead of two independent transfers.
        """
        for pid in (a, b):
            if pid not in self.players or not self.players[pid].alive:
                raise RuleError('Hand swap requires two living players')
        if a == b: raise RuleError('Hand swap requires two different players')
        hand_a = list(self.cards_in(a, '手牌'))
        hand_b = list(self.cards_in(b, '手牌'))
        e = self._new('CARD_MOVE', a, b, {'cards': hand_a + hand_b,
            'from': {uid: self.locate(uid) for uid in hand_a + hand_b},
            'to': ('HAND', None, None), 'reason': 'swap_hands',
            'swap': [a, b]}, skill=skill)
        self._stage(e, 'BEFORE_CARD_MOVE')
        if not e.cancelled:
            if hand_a:
                self.move_cards(hand_a, Zone.HAND, b, reason='swap_hands', actor=a)
            if hand_b:
                self.move_cards(hand_b, Zone.HAND, a, reason='swap_hands', actor=b)
            self._stage(e, 'CARD_MOVE_APPLY')
            self._stage(e, 'AFTER_CARD_MOVE')
        self._end(e)
        return e

    def _wine_state(self, player, bonus):
        e=self._new('WINE_STATE',target=player,payload={'bonus':bonus})
        self.players[player].wine_bonus=bonus
        self._stage(e,'WINE_STATE_CHANGED'); self._end(e)

    def replace_character_identity(self, player, template_id):
        """Replace general identity/skill group while retaining HP and max HP.

        This primitive is intended for rules such as Xu Shen, not a generic reset.
        Whether/when it may be chosen remains the owning skill's responsibility.
        """
        e = self._new('CHARACTER_IDENTITY_REPLACE', target=player,
            payload={'template_id': template_id, 'preserve_hp': True, 'preserve_max_hp': True})
        self.change_character(player, template_id, hp_mode='KEEP', preserve_marks=True)
        self._stage(e, 'CHARACTER_IDENTITY_REPLACED')
        self._end(e)

    def chain_order(self, source, target, counterclockwise_order=None):
        """Order query only; current seats 1->2->3->4 are user-confirmed CCW."""
        if counterclockwise_order is None:
            counterclockwise_order = list(self.seat_order)
        if len(counterclockwise_order) != 4 or set(counterclockwise_order) != set(self.players):
            raise RuleError('Counterclockwise ring must list each player exactly once')
        if target not in self.players or not self.players[target].alive:
            raise RuleError('Direct damage recipient must be living')
        if not self.players[target].chained:
            return [target]
        eligible = {pid for pid,p in self.players.items() if p.alive and p.chained}
        result = [target]
        if source in eligible and source != target:
            result.append(source)
        i = counterclockwise_order.index(target)
        for step in range(1,4):
            pid = counterclockwise_order[(i+step)%4]
            if pid in eligible and pid not in result:
                result.append(pid)
        return result

    def change_character(self, player, template_id, hp_mode, preserve_marks=False):
        if hp_mode not in ('KEEP', 'RESET'):
            raise RuleError('Explicit KEEP/RESET HP required')
        from .runtime_compiler import load_character
        t=load_character(self.model_root,template_id,self.strict,self.authoring)
        if self.strict and t['execution_status'] != 'EXECUTABLE':
            raise UnsupportedRule('Replacement skills not executable')
        e = self._new('CHARACTER_CHANGE', target=player, payload={'template_id': template_id, 'hp_mode': hp_mode})
        p = self.players[player]
        self.templates[template_id] = t
        from .runtime_compiler import digest
        self.template_versions[template_id]=digest(t)
        p.character = CharacterInstance(template_id, p.character.revision+1,
            copy.deepcopy(p.character.marks) if preserve_marks else {})
        if hp_mode == 'RESET':
            self.change_max_hp(player, t['base_state']['max_hp'] - p.max_hp)
            self.hp_change(player, t['base_state']['initial_hp'] - p.hp, reason='character_reset')
        self._stage(e, 'CHARACTER_CHANGED')
        self._end(e)

    def hp_change(self, target, delta, reason='lose_hp', source=None):
        e = self._new('HP_CHANGE', source, target, {'delta': delta, 'reason': reason})
        self._stage(e, 'BEFORE_HP_CHANGE')
        if not e.cancelled:
            p = self.players[target]
            old = p.hp
            p.hp = min(p.max_hp, p.hp + e.payload['delta'])
            e.payload['actual_delta'] = p.hp-old
            self._stage(e, 'HP_CHANGE')
        self._end(e)
        return e

    def lose_hp(self, target, amount=1, source=None):
        if amount < 0:
            raise RuleError('Negative HP loss')
        e = self._new('LOSE_HP', source, target, {'amount': amount})
        self._stage(e, 'BEFORE_LOSE_HP')
        if not e.cancelled:
            self.hp_change(target, -e.payload['amount'], 'lose_hp', source)
            self._stage(e, 'AFTER_LOSE_HP')
            self.dying_check(target)
        self._end(e)

    def change_max_hp(self, target, delta):
        if self.players[target].max_hp + delta < 0:
            raise RuleError('Negative max HP')
        e = self._new('MAX_HP_CHANGE', target=target, payload={'delta': delta})
        self.players[target].max_hp += delta
        if self.players[target].hp > self.players[target].max_hp:
            self.hp_change(target, self.players[target].max_hp-self.players[target].hp, 'max_hp_clamp')
        self._stage(e, 'MAX_HP_CHANGED')
        self._end(e)

    def damage(self, source, target, amount=1, nature='NORMAL', card=None, skill=None,card_view=None,subcards=None,card_use=None,propagated=False):
        if amount < 0 or nature not in ('NORMAL', 'FIRE', 'THUNDER') or not self.players[target].alive:
            raise RuleError('Invalid damage')
        e = self._new('DAMAGE', source, target, {'amount': amount, 'nature': nature,
            'card_view':copy.deepcopy(card_view or {}),'subcards':list(subcards or ([card] if card else [])),
            'card_use':card_use,'propagated':propagated}, card, skill)
        for stage in ('DAMAGE_CREATED', 'DAMAGE_CAUSING', 'BEFORE_DAMAGE', 'DAMAGE_RECEIVING', 'DAMAGE_MODIFY', 'DAMAGE_CONFIRM'):
            if stage=='DAMAGE_RECEIVING':
                e.payload['amount']+=self._numeric_rule('damage_received_bonus',0,e.target)
            self._stage(e, stage)
            if stage=='DAMAGE_CAUSING' and not e.cancelled and self.standard_runtime.query(
                    self,'damage_resolution',e.source,'DAMAGE',None)=='LOSE_HP':
                # 绝情类锁定技：本次伤害整体视为失去体力，不进入伤害结算与伤害触发。
                e.payload['converted_to_lose_hp']=True
                e.payload['final_amount']=0
                self.lose_hp(e.target,e.payload['amount'],e.source)
                self._end(e)
                if self.card_rules and not e.payload.get('propagated'): self.continue_chains()
                return e
        if not e.cancelled:
            if e.payload['amount'] < 0:
                raise RuleError('Negative modified damage')
            e.payload['final_amount'] = e.payload['amount']
            if e.payload['final_amount'] > 0:
                chain=None
                if self.card_rules and e.payload['nature']!='NORMAL' and self.players[e.target].chained:
                    order=self.chain_order(e.source,e.target)
                    if not propagated:
                        chain={'targets':order[1:],'source':e.source,'amount':e.payload['final_amount'],
                            'nature':e.payload['nature'],'card':e.card,'skill':e.skill,
                            'card_view':e.payload['card_view'],'subcards':e.payload['subcards'],'card_use':card_use,
                            'parent_event':e.event_id}
                    self.set_chained(e.target,False)
                self._stage(e, 'DAMAGE_APPLY')
                self.hp_change(e.target, -e.payload['final_amount'], 'damage', e.source)
                self.dying_check(e.target)
                if chain and chain['targets']: self.pending_chains.append(chain)
                waiting=next((r for r in self.resolution_stack if r.get('dying')==e.target),None)
                if waiting is not None:
                    waiting.setdefault('pending_damage_events',[]).append(e.event_id)
                    e.status='SUSPENDED'
                    self.event_stack.pop()
                    return e
        else:
            e.payload['final_amount'] = 0
        self._finish_damage(e)
        return e

    def _finish_damage(self, e, continue_chain=True):
        from .advanced_mechanisms import finish_damage_bonuses
        finish_damage_bonuses(self,e)
        if not e.cancelled and e.payload.get('final_amount',0)>0:
            self._stage(e,'AFTER_DAMAGE_CAUSED')
            self._stage(e,'AFTER_DAMAGE')
        for recipient in e.payload.get('post_damage_draws',[]):
            waiting=next((r for r in self.resolution_stack if r.get('dying')==recipient),None)
            if waiting is not None:
                waiting.setdefault('post_rescue_lost_hp_draws',[]).append(recipient)
            elif self.players[recipient].alive:
                self.draw(recipient,max(0,self.players[recipient].max_hp-self.players[recipient].hp))
        self._end(e)
        if continue_chain and self.card_rules and not e.payload.get('propagated'): self.continue_chains()

    def recover(self, target, amount=1, source=None):
        if amount < 0 or not self.players[target].alive:
            raise RuleError('Invalid recover')
        e = self._new('RECOVER', source, target, {'amount': amount})
        for stage in ('RECOVER_CREATED', 'BEFORE_RECOVER', 'RECOVER_MODIFY'):
            self._stage(e, stage)
        if not e.cancelled:
            if e.payload['amount'] < 0:
                raise RuleError('Negative modified recover')
            self._stage(e, 'RECOVER_APPLY')
            child = self.hp_change(target, e.payload['amount'], 'recover', source)
            e.payload['actual_amount'] = child.payload.get('actual_delta', 0)
            self._stage(e, 'AFTER_RECOVER')
        self._end(e)
        return e

    def resume_chain(self):
        if self.resolution_stack: raise RuleError('Resolve dying before chain continuation')
        self.continue_chains()

    def open_response(self, responder, requested, operation='use_card', chain_parent=None,total_required=1,remaining_required=None):
        if operation not in ('use_card', 'play_card'):
            raise RuleError('Unknown response semantics')
        source_event = self.event_stack[-1].event_id if self.event_stack else None
        if source_event is None:
            raise RuleError('Response must be attached to an event')
        cards = [c for c in self.cards_in(responder, '手牌') if self.response_matches(self.effective(c,'name',responder,'response'),requested)]
        w = ResponseWindow(f'W{len(self.response_windows)+1:06}', source_event, responder, requested, operation, cards, chain_parent=chain_parent)
        w.total_required=total_required
        w.remaining_required=total_required if remaining_required is None else remaining_required
        w.valid_responses=[uid for uid in cards if self.response_allowed(w,self.card_view(uid,responder))]
        self.response_windows.append(w)
        e = self._new('RESPONSE_WINDOW', target=responder, payload={'window_id': w.window_id, 'requested': requested, 'operation': operation,
            'total_required':w.total_required,'remaining_required':w.remaining_required})
        self._stage(e, 'RESPONSE_WINDOW_OPEN')
        self._end(e)
        return w

    def response_allowed(self,window,view):
        use=next((e for e in self.events if e.event_id==window.source_event),None)
        if not use:return True
        ban=use.payload.get('response_suit_ban') or {}
        if ban and window.responder==ban.get('target') and view.get('suit') in (ban.get('suits') or []):
            return False
        for (owner,sid),data in self.standard_runtime.installed.items():
            rule=data['program'].get('blocked_opponent_responses')
            if not rule or not self.standard_runtime.enabled(self,owner,sid) or owner==window.responder:continue
            if rule.get('owner_when') and not self.standard_runtime.eval(
                    rule['owner_when'],{'world':self,'owner':owner,'skill_id':sid,'args':{},'event':None}):continue
            if rule.get('responder_resource'):
                # “拥有某标记的角色不能响应你对其使用的牌”：按响应者自身的标记判定，
                # 不波及同一次结算中没有标记的其他目标。
                if use.source!=owner: continue
                responder=window.responder
                if self.players[responder].character.marks.get(rule['responder_resource'],0)<=0: continue
                if responder not in use.payload.get('targets',[]): continue
                if rule['operation'] not in ('ANY',window.operation): continue
                if view.get('name') in rule['names']:
                    try:
                        from .standard_runtime import mark_triggered
                        mark_triggered(self, sid)
                    except Exception:
                        pass
                    return False
                continue
            if rule.get('responder_hp_at_least_owner'):
                # “体力值不小于你的角色不能响应你的杀”：按响应者与拥有者的体力比较。
                if use.source!=owner: continue
                responder=window.responder
                if responder not in use.payload.get('targets',[]): continue
                if rule['operation'] not in ('ANY',window.operation): continue
                if view.get('name') not in rule['names']: continue
                if self.players[responder].hp>=self.players[owner].hp:
                    try:
                        from .standard_runtime import mark_triggered
                        mark_triggered(self, sid)
                    except Exception:
                        pass
                    return False
                continue
            if rule.get('use_suit'):
                # “你使用的某花色牌不能被响应”：按使用牌的花色判定。
                if use.source!=owner: continue
                if rule['operation'] not in ('ANY',window.operation): continue
                card_view=use.payload.get('card_view') or {}
                if card_view.get('suit')!=rule['use_suit']: continue
                if view.get('name') in rule['names']:
                    try:
                        from .standard_runtime import mark_triggered
                        mark_triggered(self, sid)
                    except Exception:
                        pass
                    return False
                continue
            if rule.get('all_responses'):
                # “你的回合外，其他角色不能响应你使用的牌”。
                if use.source != owner or window.responder == owner:
                    continue
                try:
                    from .standard_runtime import mark_triggered
                    mark_triggered(self, sid)
                except Exception:
                    pass
                return False
            if rule.get('responder_hand_color'):
                # “其他角色只能以某颜色的手牌或虚拟牌响应你此阶段使用的牌”。
                if use.source != owner or window.responder == owner: continue
                required=self.standard_runtime.eval(rule['responder_hand_color'],
                    {'world':self,'owner':owner,'skill_id':sid,'args':{},'event':None})
                if not required: continue
                if rule.get('operation') not in (None,'ANY',window.operation): continue
                if view.get('color')!=required:
                    try:
                        from .standard_runtime import mark_triggered
                        mark_triggered(self, sid)
                    except Exception:
                        pass
                    return False
                continue
            if (use.payload.get('name') in rule['use_names'] and owner in [use.source]+use.payload.get('targets',[]) and
                window.operation==rule['operation'] and view.get('name') in rule['names']):return False
        for (owner,sid),data in self.standard_runtime.installed.items():
            rule=data['program'].get('self_response_blocked')
            if not rule or owner!=window.responder:continue
            if not self.standard_runtime.enabled(self,owner,sid):continue
            use_source=use.source
            if rule.get('own_turn_only') and self.turn_state.get('actor')!=owner:continue
            if use_source==owner:continue
            try:
                from .standard_runtime import mark_triggered
                mark_triggered(self, sid)
            except Exception:
                pass
            return False
        for modifier in self.modifiers:
            if modifier.property!='cannot_respond_names' or modifier.player!=window.responder:
                continue
            if not self.modifier_effective(modifier):
                continue
            if view.get('name') in (modifier.value or []):
                return False
        return True

    def turn_card_use_prohibited(self,player,view,operation):
        """Turn-scoped use bans declared by another character's skill.

        A rule such as 完杀 is owned by the character whose turn it is, but it
        restricts every other player. The query is therefore asked of each
        living owner and the current player is checked against it here.
        """
        if operation not in ('USE','PLAY'): return False
        dying=self.players[player].hp<=0
        for owner in list(self.players):
            rules=self.standard_runtime.query(self,'turn_card_use_prohibited',owner,[])
            if isinstance(rules,dict): rules=[rules]
            for rule in rules or []:
                if not isinstance(rule,dict): continue
                if rule.get('owner_turn_only') and self.turn_state.get('actor')!=owner: continue
                if rule.get('other_players_only') and player==owner: continue
                if rule.get('owner_only') and player!=owner: continue
                if rule.get('except_dying') and dying: continue
                if view.get('name') in rule.get('names',[]): return True
        return False

    def self_card_use_prohibited(self,player,view,operation):
        """技能对“自己使用某牌名”的限制（如禁酒的【酒】只能当【杀】）。"""
        rules=self.standard_runtime.query(self,'self_card_use_prohibited',player,[])
        if isinstance(rules,dict): rules=[rules]
        for rule in rules or []:
            if not isinstance(rule,dict): continue
            if rule.get('operations') and operation not in rule['operations']: continue
            if view.get('name') in rule.get('names',[]): return True
        return False

    def turn_card_use_exempt(self,player):
        """本回合“前X张牌无距离和次数限制”剩余的豁免次数（不消耗）。"""
        rule=self.standard_runtime.query(self,'turn_card_use_exempt',player,None)
        if not isinstance(rule,dict): return 0
        count=rule.get('count')
        if type(count) is not int or count<=0: return 0
        key=(player,'turn_card_use_exempt',self.turn_state['number'])
        return max(0,count-self.usage_counter.get(key,0))

    def consume_card_use_exempt(self,player):
        key=(player,'turn_card_use_exempt',self.turn_state['number'])
        self.usage_counter[key]=self.usage_counter.get(key,0)+1

    def card_gained_this_turn(self, player, uid):
        """该牌是否为本回合由该角色获得（用于“只能使用本回合获得的手牌”类限制）。"""
        start = 0
        for index, event in enumerate(self.events):
            if event.event_type == 'TURN_START' and event.source == player:
                start = index
        for event in self.events[start:]:
            if event.event_type != 'CARD_MOVE' or event.cancelled or event.target != player:
                continue
            destination = event.payload.get('to') or ()
            if destination and destination[0] == 'HAND' and uid in event.payload.get('cards', []):
                return True
        return False

    def card_operation_allowed(self,player,view,operation,context='ACTIVE',uid=None):
        if self.turn_card_use_prohibited(player,view,operation): return False
        if self.self_card_use_prohibited(player,view,operation): return False
        if uid is not None and operation in ('USE','PLAY') and any(
                m.property=='gained_this_turn_use_prohibited' and m.player==player
                and isinstance(m.value,dict)
                and view.get('name') not in m.value.get('except_names',[])
                and self.card_gained_this_turn(player,uid) for m in self.modifiers):
            return False
        if operation=='USE' and any(m.property=='card_category_prohibited' and m.player==player
                and isinstance(m.value,dict) and view.get('category') in m.value.get('categories',[])
                and self.modifier_effective(m) for m in self.modifiers):
            return False
        if any(m.property=='card_operation_prohibited' and m.player==player and isinstance(m.value,dict) and
               m.value.get('color')==view.get('color') and operation in m.value.get('operations',[]) for m in self.modifiers):
            return False
        # Name-based prohibition is a separate contract: it survives color
        # changes and applies to every zone the operation may draw from. A rule
        # may be limited to active use so that "cannot use" stays distinct from
        # "cannot respond with" the same card name.
        return not any(m.property=='card_name_prohibited' and m.player==player and isinstance(m.value,dict) and
            not (m.value.get('active_only') and context!='ACTIVE') and
            view.get('name') in m.value.get('names',[]) and operation in m.value.get('operations',['USE','PLAY'])
            for m in self.modifiers)

    def modifier_effective(self,modifier):
        return not (isinstance(modifier.value,dict) and modifier.value.get('requires_enabled')) or self.standard_runtime.enabled(self,modifier.player,modifier.source_skill)

    def remove_modifier(self,property,player=None,source_skill=None):
        """提前结束技能施加的持续修正（例如“直到其使用伤害牌”）。"""
        self.modifiers=[m for m in self.modifiers
            if not (m.property==property
                    and (player is None or m.player==player)
                    and (source_skill is None or m.source_skill==source_skill))]

    @staticmethod
    def response_matches(name, requested):
        return name in ('杀','火杀','雷杀') if requested=='杀' else name==requested

    def dying_check(self, player):
        e = self._new('DYING_CHECK', target=player)
        self._stage(e, 'DYING_CHECK')
        if self.players[player].hp <= 0 and self.players[player].alive:
            self._stage(e, 'DYING_ENTER')
            if self.players[player].hp>0:
                self._stage(e,'DYING_EXIT');self._end(e);return
            # Suspension is explicit: no automatic pass, death or policy choice.
            if not any(r.get('dying') == player for r in self.resolution_stack):
                self.resolution_stack.append({'dying': player, 'parent_event': e.event_id, 'required_recovery': 1-self.players[player].hp})
            self._stage(e, 'ASK_PEACH')
            self._stage(e, 'DYING_STATE')
        self._end(e)

    def resolve_dying(self, player, rescue_exhausted=False):
        if not any(r.get('dying') == player for r in self.resolution_stack):
            raise RuleError('No dying resolution')
        if self.players[player].hp <= 0 and not rescue_exhausted:
            raise RuleError('Rescue decisions still required')
        e = self._new('DYING_RESOLVE', target=player)
        self._stage(e, 'DYING_RESOLVE')
        record=next(r for r in self.resolution_stack if r.get('dying')==player)
        self.resolution_stack = [r for r in self.resolution_stack if r.get('dying') != player]
        if self.players[player].hp <= 0:
            self.death(player,cause_event=record['parent_event'])
        elif self.players[player].alive:
            for recipient in record.get('post_rescue_lost_hp_draws',[]):
                self.draw(recipient,max(0,self.players[recipient].max_hp-self.players[recipient].hp))
        if self.players[player].alive and self.players[player].hp>0:
            self._stage(e,'DYING_EXIT')
        self._end(e)
        for event_id in record.get('pending_damage_events',[]):
            damage_event=next(event for event in self.events if event.event_id==event_id)
            self.event_stack.append(damage_event)
            self._finish_damage(damage_event,continue_chain=False)
        if self.match_state['ended'] and not self.resolution_stack:
            self.pending_chains.clear()
            for use_id,pending in list(self.pending_uses.items()):
                if pending.get('waiting_dying'):
                    use_event=next(event for event in self.events if event.event_id==use_id)
                    self.event_stack.append(use_event)
                    self._finish_use(use_event)
            for event_id,state in list(self.pending_draws.items()):
                draw_event=next(event for event in self.events if event.event_id==event_id)
                draw_event.cancelled=True;draw_event.payload['interrupted_reason']='MATCH_ENDED'
                self.event_stack.append(draw_event);self._end(draw_event);self.pending_draws.pop(event_id)
            for event_id in reversed(list(self.pending_skills)):
                if self.continuation_ready(self.pending_skills[event_id]):self.standard_runtime.resume(self,event_id)

    def rescue(self, actor, target, uid):
        """Physical Peach/self-Wine rescue; command arrival order determines order."""
        if not any(r.get('dying') == target for r in self.resolution_stack) or self.players[target].hp > 0:
            raise RuleError('Target is not waiting for rescue')
        virtual=isinstance(uid,dict)
        materials=uid.get('subcards',[]) if virtual else [uid]
        zones=uid.get('allowed_material_zones',['HAND']) if virtual else ['HAND']
        if not self.players[actor].alive or any(self.locate(c)[1]!=actor or self.locate(c)[0] not in zones for c in materials):
            raise RuleError('Rescue card must be rescuer hand card')
        view=self.card_view(uid,actor); name=view['name']
        if not self.card_operation_allowed(actor,view,'USE',uid=uid):raise RuleError('Skill prohibits this rescue card use')
        if name not in ('桃','酒') or (name == '酒' and actor != target):
            raise RuleError('Peach can rescue others; Wine can only rescue self')
        e = self._new('CARD_USE', actor, target, {'name': name, 'context': 'dying_rescue',
            'operation': 'use_card', 'targets': [target], 'subcards': materials, 'card_view':view}, card=None if virtual else uid,
            skill=uid.get('source_skill') if virtual else None)
        for stage in ('CARD_USE_DECLARE','CARD_USE_VALIDATE','CARD_USE_COST'):
            self._stage(e, stage)
        if not e.cancelled:
            self.move_cards(materials,Zone.PROCESSING,reason='use_card',actor=actor)
            self._stage(e,'CARD_USE_CONFIRMED')
            self._stage(e,'CARD_USING')
            self._stage(e,'CARD_RESOLVE_BEGIN')
            self.recover(target,1+int(view.get('heal_bonus',0) or 0),source=actor)
            self._agent_rescue_passes=[]
            remaining = next(r for r in self.resolution_stack if r.get('dying') == target)
            remaining['required_recovery'] = max(0,1-self.players[target].hp)
            self._stage(e,'CARD_RESOLVE_END')
            self._stage(e,'CARD_USE_END')
            remaining=[c for c in materials if self.locate(c)[0]=='PROCESSING']
            if remaining:
                self.move_cards(remaining,Zone.DISCARD_PILE,reason='use_cleanup')
            if self.players[target].hp > 0:
                self.resolve_dying(target)
        self._end(e)

    def death(self, player,cause_event=None):
        p = self.players[player]
        if not p.alive:
            raise RuleError('Already dead')
        cause=next((e for e in self.events if e.event_id==cause_event),None)
        while cause and cause.event_type not in ('DAMAGE','LOSE_HP'):
            cause=next((e for e in self.events if e.event_id==cause.parent_event),None)
        killer=cause.source if cause and cause.event_type=='DAMAGE' and cause.target==player and cause.payload.get('final_amount',0)>0 else None
        e = self._new('DEATH', source=killer,target=player,payload={'cause_event':cause_event,'killer':killer})
        for stage in ('DEATH_BEGIN', 'DEATH_CONFIRM'):
            self._stage(e, stage)
        if not e.cancelled:
            p.alive = False
            self._stage(e, 'DEATH_EFFECT')
            # Ordered skill hooks may obtain some/all cards before default cleanup.
            self._stage(e, 'DEATH_CARD_DISPOSITION')
            cards = [uid for key,values in self.zones.items() if key[1] == player for uid in values]
            if cards:
                self.move_cards(cards, Zone.DISCARD_PILE, reason='death')
            teams = {v.team for v in self.players.values() if v.alive}
            if len(teams) <= 1:
                end = self._new('MATCH_END', payload={'winner': next(iter(teams), None)})
                self.match_state.update(ended=True, winner=end.payload['winner'])
                self._stage(end, 'MATCH_END')
                self._end(end)
            else:
                for ally in self.players.values():
                    if ally.alive and ally.team == p.team:
                        self.draw(ally.player_id, 1)
            self._stage(e, 'DEATH_END')
        self._end(e)

    def pindian_choices(self, source, target):
        if source == target or source not in self.players or target not in self.players:
            raise RuleError('Invalid pindian players')
        if not self.players[source].alive or not self.players[target].alive:
            raise RuleError('Pindian requires living players')
        if not self.cards_in(source,'手牌') or not self.cards_in(target,'手牌'):
            raise RuleError('Empty-hand player cannot initiate or be targeted by pindian')
        return [{'player': player, 'valid_cards': self.cards_in(player, '手牌'),
            'required_count': 1, 'allow_pass': False,
            'operation': 'play_card' if player == target else 'PINDIAN_SUBMIT',
            'operation_semantics': 'user_confirmed_20261007'} for player in (source,target)]

    def pindian(self, source, target, source_card, target_card):
        if source == target or not self.players[source].alive or not self.players[target].alive:
            raise RuleError('Invalid pindian players')
        for player, uid in ((source, source_card), (target, target_card)):
            if self.locate(uid) != ('HAND', player, None):
                raise RuleError('Pindian requires one hand card per participant')
        e = self._new('PINDIAN', source, target, {'cards': [source_card, target_card],
            'selection_windows': self.pindian_choices(source,target),
            'target_submission_is_discard': False,
            'submission_operations': {source: 'PINDIAN_SUBMIT', target: 'play_card'},
            'submission_operation_status': 'USER_CONFIRMED',
            'ranks': [self.effective(source_card, 'rank', source, 'pindian'), self.effective(target_card, 'rank', target, 'pindian')]})
        self._stage(e, 'PINDIAN_SELECTED')
        self.move_cards([source_card], Zone.PROCESSING, reason='pindian_submit', actor=source)
        played = self._new('CARD_PLAY', source=target, payload={'operation': 'play_card',
            'context': 'pindian', 'pindian_event': e.event_id,
            'effective_name': self.effective(target_card, 'name', target, 'pindian')}, card=target_card)
        self._stage(played, 'PLAY_DECLARE')
        self.move_cards([target_card], Zone.PROCESSING, reason='play_card', actor=target)
        self._stage(played, 'CARD_PLAYING')
        self._stage(played, 'PLAY_FINISHED')
        self._end(played)
        self._stage(e, 'PINDIAN_REVEAL')
        self._stage(e, 'PINDIAN_MODIFY')
        a, b = e.payload['ranks']
        if not all(isinstance(n, int) and 1 <= n <= 13 for n in (a, b)):
            raise RuleError('Pindian needs effective rank 1..13')
        e.payload['result'] = 'WIN' if a > b else 'TIE' if a == b else 'LOSE'
        self._stage(e, 'PINDIAN_RESULT')
        remaining = [uid for uid in (source_card, target_card) if self.locate(uid)[0] == 'PROCESSING']
        self.move_cards(remaining, Zone.DISCARD_PILE, reason='pindian_cleanup')
        self._stage(e, 'PINDIAN_END')
        self._end(e)
        return e.payload['result']

    def zhulu(self, owner, participants, submitted, source_skill=None):
        """多人逐鹿：共享 PINDIAN 事件生命周期，唯一最大点数者获胜。

        参与角色各自交出一张手牌，全部提交前不移动、不公开；提交后同时亮出。
        牌保留在 PROCESSING，由 zhulu_end() 统一清理，便于技能在 PINDIAN_RESULT
        之后改写逐鹿牌的归属。参与人数至少 2，平局最高点无人获胜。
        """
        participants = list(participants)
        if len(participants) < 2 or len(set(participants)) != len(participants):
            raise RuleError('Zhulu requires at least two distinct participants')
        for player in participants:
            if player not in self.players or not self.players[player].alive:
                raise RuleError('Zhulu requires living participants')
            uid = submitted.get(player)
            if self.locate(uid) != ('HAND', player, None):
                raise RuleError('Zhulu requires one hand card per participant')
        cards = [submitted[player] for player in participants]
        ranks = {player: self.effective(submitted[player], 'rank', player, 'pindian')
                 for player in participants}
        if not all(type(rank) is int and 1 <= rank <= 13 for rank in ranks.values()):
            raise RuleError('Zhulu needs effective rank 1..13')
        e = self._new('PINDIAN', source=owner, payload={
            'subtype': 'ZHULU', 'participants': participants, 'cards': cards,
            'submitted_cards': cards, 'committed': dict(submitted),
            'ranks_by_player': dict(ranks), 'simultaneous': True,
            'choices_visibility': 'PRIVATE_UNTIL_ALL_SUBMITTED',
            'material': {'owner': 'EACH_PARTICIPANT', 'zones': ['HAND'], 'count': 1}},
            skill=source_skill)
        self._stage(e, 'PINDIAN_SELECTED')
        self.move_cards(cards, Zone.PROCESSING, reason='pindian_submit', actor=owner,
                        source_skill=source_skill)
        self._stage(e, 'PINDIAN_REVEAL')
        self._stage(e, 'PINDIAN_MODIFY')
        ranks = e.payload['ranks_by_player']
        if set(ranks) != set(participants) or not all(
                type(rank) is int and 1 <= rank <= 13 for rank in ranks.values()):
            raise RuleError('Modified zhulu ranks must stay integral 1..13')
        maximum = max(ranks.values())
        winners = [player for player in participants if ranks[player] == maximum]
        winner = winners[0] if len(winners) == 1 else None
        non_winners = [player for player in participants if player != winner]
        e.payload.update(winner=winner, non_winners=non_winners,
                         result='UNIQUE_MAX' if winner else 'TIED_MAX_NO_WINNER')
        self._stage(e, 'PINDIAN_RESULT')
        return e

    def zhulu_end(self, event):
        """结束逐鹿并按契约清理仍留在 PROCESSING 的逐鹿牌。"""
        if event.event_type != 'PINDIAN' or event.payload.get('subtype') != 'ZHULU':
            raise RuleError('Not a zhulu event')
        if getattr(event, 'status', None) in ('RESOLVED', 'CANCELLED'):
            return
        if not any(e is event for e in self.event_stack):
            # 逐鹿事件在濒死挂起期间被移出事件栈：恢复时补回栈顶，保证清理可正常收尾。
            self.event_stack.append(event)
        remaining = [uid for uid in event.payload['submitted_cards']
                     if self.locate(uid)[0] == 'PROCESSING']
        if remaining:
            self.move_cards(remaining, Zone.DISCARD_PILE, reason='pindian_cleanup',
                            actor=event.source, source_skill=event.skill)
        self._stage(event, 'PINDIAN_END')
        self._end(event)

    def snapshot(self):
        return {'players': {k: asdict(v) for k, v in self.players.items()},
            'agent_pending':self._agent_pending,'agent_rescue_passes':self._agent_rescue_passes,
            'template_versions':self.template_versions,
            'zones': [{'zone': k, 'cards': v} for k, v in self.zones.items()],
            'seats': self.seat_order, 'match': self.match_state, 'turn': self.turn_state,
            'phase': self.phase_state, 'modifiers': [asdict(m) for m in self.modifiers],
            'usage': sorted([(list(k), v) for k, v in self.usage_counter.items()]),
            'rule_charges': sorted([(list(k), v) for k, v in self.rule_charges.items()]),
            'turn_marks': sorted([(list(k), v) for k, v in self.turn_marks.items()]),
            'responses': [asdict(w) for w in self.response_windows],
            'pending_uses': self.pending_uses,
            'pending_skills': self.pending_skills,
            'pending_draws': self.pending_draws,
            'extra_turn_queue':self.extra_turn_queue,
            'normal_turn_anchor':self._normal_turn_anchor,
            'delayed_cards': self.delayed_cards,
            'pending_chains':self.pending_chains,'card_rules':self.card_rules,
            'standard_rules': [{'owner':owner,'skill_id':sid,'program_sha256':data['program_sha256']} for (owner,sid),data in self.standard_runtime.installed.items()],
            'last_phase': self._last_phase,
            'resolutions': self.resolution_stack, 'rng': self.rng.getstate(),
            'events': [asdict(e) for e in self.events]}

    def digest(self):
        # Card-move dictionaries use card IDs as keys; all snapshot keys are JSON-safe.
        data = json.dumps(self.snapshot(), ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(data.encode('utf8')).hexdigest()

    def enable_standard_rules(self, player, skills=None):
        self.standard_runtime.install(self,player,skills)

    def activate_skill(self, player, skill, cards=None, target=None, reward=None):
        return self.standard_runtime.activate(self,player,skill,cards,target,reward)

    def skill_window_available(self,owner,timing,window_id=None,rescue_target=None):
        if not self.players[owner].alive: return False
        node=timing['event']
        if node=='PHASE_ACTIVE_WINDOW':
            return not window_id and not rescue_target and self.turn_state['actor']==owner and self.phase_state['phase']==timing['phase'] and not (self.resolution_stack or self.pending_uses or self.pending_skills or self.pending_draws or self.pending_chains)
        if node=='RESPONSE_WINDOW_OPEN':
            window=next((w for w in self.response_windows if w.window_id==window_id and w.responder==owner and w.result is None),None)
            return bool(window and window.requested_response in timing.get('responses',[]) and not self.resolution_stack)
        if node=='DYING_RESPONSE':
            return bool(rescue_target and any(r.get('dying')==rescue_target for r in self.resolution_stack) and self.players[rescue_target].hp<=0)
        return False

    def resume_skill(self, event_id):
        self.standard_runtime.resume(self,event_id)

    def rescue_skill(self,player,skill):
        from .ji_runtime_extensions import activate_rescue
        return activate_rescue(self,player,skill,{})

    def queue_extra_turn(self,player,source_skill=None,after_turn=None):
        if player not in self.players or not self.players[player].alive:raise RuleError('Extra turn recipient must be alive')
        self.extra_turn_queue.append({'player':player,'source_skill':source_skill,'after_turn':self.turn_state['number'] if after_turn is None else after_turn})

    def faction_pool(self,faction,exclude=None):
        """Known characters of one faction, read from the shared faction roster."""
        if GameWorld._FACTION_ROSTER is None:
            path=ROOT/'武将建模'/'世界'/'势力名册.json'
            data=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
            GameWorld._FACTION_ROSTER={}
            for row in data.get('characters',[]):
                GameWorld._FACTION_ROSTER.setdefault(row['faction'],[]).append(row['template_id'])
        pool=[tid for tid in GameWorld._FACTION_ROSTER.get(faction,[]) if tid!=exclude]
        return pool

    def acquire_skill(self,player,template_id,skill_id):
        if player not in self.players or not self.players[player].alive:raise RuleError('Skill recipient must be alive')
        if (player,skill_id) in self.standard_runtime.installed:return
        from .runtime_compiler import load_character,digest
        template=load_character(self.model_root,template_id,self.strict,self.authoring)
        if not any(s['skill_id']==skill_id and s['status']=='EXECUTABLE' for s in template['skills']):raise RuleError('Acquired skill needs installed source-bound executable rules')
        self.templates[template_id]=template;self.template_versions[template_id]=digest(template)
        self.players[player].character.acquired_skills.append(skill_id)
        self.standard_runtime.install(self,player,[skill_id],template_id=template_id)
        e=self._new('SKILL_ACQUIRE',target=player,payload={'skill_id':skill_id,'template_id':template_id})
        self._stage(e,'SKILL_ACQUIRED');self._end(e)

    def dispatch_gained_skill(self,event,skill_id):
        """Run only the handlers of a skill gained during the running window.

        A skill gained at a timing point may act at that same point; running the
        whole stage again would repeat every other owner's trigger, so only the
        newly installed handlers are dispatched.
        """
        for priority,registered,handler,owner in list(self.triggers.handlers.get(event.stage,[])):
            if registered!=skill_id:continue
            if hasattr(handler,'applicable') and not handler.applicable(self,event):continue
            event.payload.setdefault('trigger_log',[]).append(
                {'stage':event.stage,'skill_id':skill_id,'owner':owner,'gained_in_window':True})
            handler(self,event)

    def use_followup_slash(self,player,previous_use,uid):
        previous=next((e for e in self.events if e.event_id==previous_use and e.event_type=='CARD_USE'),None)
        if not previous or previous.status!='RESOLVED' or not previous.payload.get('followup_available') or previous.payload['followup_source']!=player:
            raise RuleError('No available follow-up slash')
        if not (self.standard_runtime.query(self,'slash_followup_on_dodge',player,False) or (self.card_rules and self.weapon_name(player)=='青龙偃月刀')):
            raise RuleError('Follow-up weapon rule no longer enabled')
        if self.card_view(uid,player)['name'] not in ('杀','火杀','雷杀'):
            raise RuleError('Follow-up requires slash')
        return self.use_card(player,uid,[previous.payload['followup_target']],followup_id=previous_use)

    def use_skill_card(self,player,skill,cards,targets=None,window_id=None,rescue_target=None,name=None):
        return self.standard_runtime.use_conversion(self,player,skill,cards,targets,window_id,rescue_target,name)

    def command(self, command_name, skill_choices=None, **arguments):
        allowed = {'start_match', 'start_turn', 'start_phase', 'end_phase', 'end_turn',
            'draw', 'move_cards', 'damage', 'recover', 'lose_hp', 'resolve_dying',
            'swap_seats', 'change_character', 'add_modifier', 'pindian'}
        allowed |= {'equip', 'judge', 'use_card', 'respond', 'resume_use', 'change_max_hp'}
        allowed |= {'validate_target'}
        allowed |= {'replace_character_identity', 'rescue'}
        allowed |= {'enable_standard_rules','activate_skill','resume_skill','resume_draw','rescue_skill','acquire_skill'}
        allowed |= {'use_skill_card'}
        allowed |= {'use_followup_slash'}
        allowed |= {'select_effect_card'}
        allowed |= {'set_chained','resume_chain','choose_trick_card','choose_fire_attack','respond_equipment'}
        allowed |= {'use_weapon_card'}
        allowed |= {'turn_over','skip_phase'}
        allowed |= {'agent_action'}
        if command_name not in allowed:
            raise RuleError('Unknown world command')
        if self.match_state['ended']:
            raise RuleError('Match ended; external game commands forbidden')
        # Roll back partial failure, including RNG and stacks.
        # Search forks are thrown away on errors; the live world always retains
        # transactional rollback. SkillChoiceRequired captures its frame itself.
        disposable=getattr(self,'_disposable_search_branch',False)
        saved = None if disposable else copy.deepcopy({k: v for k, v in self.__dict__.items() if k != 'triggers'})
        saved_handlers=None if disposable else {stage:list(handlers) for stage,handlers in self.triggers.handlers.items()}
        if skill_choices is not None:
            self._skill_choices = copy.deepcopy(skill_choices)
        else:
            # 未显式提供时不覆盖已排队的技能选择（定向场景/测试可预先布置答案）
            self._skill_choices = getattr(self, '_skill_choices', {})
        try:
            result = getattr(self, command_name)(**arguments)
        except Exception:
            if saved is not None:
                self.__dict__.update(saved)
                self.triggers.handlers=saved_handlers
            raise
        if skill_choices is not None:
            self._skill_choices={}
        recorded=copy.deepcopy(arguments)
        if skill_choices is not None: recorded['skill_choices']=copy.deepcopy(skill_choices)
        self.commands.append({'operation': command_name, 'arguments': recorded})
        return result

    def observe(self,player):
        from .agent_api import observe
        return observe(self,player)

    def legal_actions(self,player):
        from .agent_api import legal_actions
        return legal_actions(self,player)

    def step(self,action):
        from .agent_api import step
        return step(self,action)

    def behavior_summary(self):
        """V0.1 行为统计：由事件流自动计算，供日志/评测直接读取。"""
        from .behavior_stats import BehaviorStats
        stats=BehaviorStats(self)
        stats.observe()
        return stats.summary()

    def note_kill_opportunity(self,seat):
        """标记该座位当前存在对濒死敌人的攻击动作（由驱动在决策点调用）。"""
        counter=self.__dict__.setdefault('kill_opportunities',{})
        counter[seat]=counter.get(seat,0)+1

    def agent_action(self,action):
        from .agent_api import apply_action
        return apply_action(self,action)

    def replay(self):
        from .runtime_compiler import load_character,digest
        for tid,version in self.template_versions.items():
            if digest(load_character(self.model_root,tid,self.strict,self.authoring))!=version:
                raise UnsupportedRule('Replay requires the original runtime template versions')
        # Initial templates are retained in the first construction, independently of swaps.
        world = GameWorld(self.initial_templates, self.seed, self.model_root, self.strict,self.card_rules,self.authoring)
        for stage,handlers in self.triggers.handlers.items():
            for handler in handlers:
                if handler[1] not in self._native_skill_ids:
                    world.triggers.handlers.setdefault(stage,[]).append(handler)
        for cmd in self.commands:
            world.command(cmd['operation'], **cmd['arguments'])
        return world
