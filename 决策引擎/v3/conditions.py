"""Typed, observation-scoped V3 conditions and observed dependency edges.

The world remains the only rules engine. A dependency edge is evidence from an
actual cloned-world transition, not a forecast about every possible outcome.
Pass only a player's observation-compatible world; hidden cards are never read
from zones by this module. Opponent-specific actions are not enumerated.
"""
from dataclasses import asdict, dataclass
import json
from typing import Any

from 世界模型.phase_system import CANONICAL_PHASES


@dataclass(frozen=True, order=True)
class ConditionKey:
    kind: str
    subject: str
    qualifier: str = ''


@dataclass(frozen=True)
class Fact:
    key: ConditionKey
    value: Any
    source: str
    timing: str
    duration: str

    def to_dict(self):
        return asdict(self)


@dataclass
class ConditionState:
    actor: str
    revision: int
    facts: dict[ConditionKey, Fact]

    def get(self, kind, subject, qualifier='', default=None):
        fact = self.facts.get(ConditionKey(kind, subject, qualifier))
        return default if fact is None else fact.value

    def to_list(self):
        return [self.facts[key].to_dict() for key in sorted(self.facts)]


def action_key(action):
    """An action's semantic identity, independent of revision and action_id."""
    return json.dumps({'actor': action['actor'], 'type': action['type'],
                       'operation': action['operation'],
                       'parameters': action['parameters']},
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def capture(world, actor, actions=None):
    """Build facts using observe, public phase profiles, and supplied legal actions.

    Enemy hands are represented by counts only unless observe exposes them.
    Phase status belongs only to the current turn owner; other players' declared
    profiles are not confused with the current actor's skip records.
    """
    obs = world.observe(actor)
    phase = obs['phase']['phase']
    timing = 'PHASE_ACTIVE_WINDOW' if phase == 'PLAY' else 'OBSERVATION'
    facts = {}

    def add(kind, subject, value, qualifier='', source='GameWorld.observe', duration='UNTIL_STATE_CHANGE'):
        key = ConditionKey(kind, subject, qualifier)
        facts[key] = Fact(key, value, source, timing, duration)

    add('CURRENT_PHASE', obs['turn_order']['current_actor'] or '', phase)
    add('DRAW_PILE_COUNT', 'WORLD', obs['draw_pile_count'])
    add('MATCH_ENDED', 'WORLD', obs['match']['ended'])
    for pid, p in obs['players'].items():
        add('RELATION', pid, 'SELF' if pid == actor else ('ALLY' if p['team'] == obs['identity']['team_id'] else 'ENEMY'))
        add('CHARACTER', pid, p['template_id'], duration='UNTIL_CHARACTER_CHANGE')
        for name in ('hp', 'max_hp', 'armor', 'alive', 'hand_count', 'wine_bonus'):
            add(name.upper(), pid, p[name])
        add('ATTACK_RANGE', pid, p['rules']['attack_range'])
        add('SLASH_LIMIT', pid, p['rules']['slash_limit'])
        profile = world.phase_profile(pid)
        for item in CANONICAL_PHASES:
            declared = item in profile['phases']
            add('PHASE_DECLARED', pid, declared, item, 'CharacterModel.phase_profile', 'UNTIL_CHARACTER_CHANGE')
            if pid == obs['turn_order']['current_actor']:
                record = obs['turn'].get('phase_records', {}).get(item, {})
                status = record.get('status', 'PENDING' if declared else 'NOT_PRESENT')
                add('PHASE_STATUS', pid, status, item, 'GameWorld.phase_records', 'TURN_END')
        for skill in p['skills']:
            sid = skill['skill_id']
            add('SKILL_ENABLED', pid, sid not in p['disabled_skills'], sid,
                'GameWorld.observe.skill_states')
        for area, kind in (('hand', 'HAND_CARD'), ('equipment', 'EQUIPMENT_CARD'), ('judge', 'JUDGE_CARD')):
            for card in p.get(area, []):
                add(kind, pid, card['name'], card['uid'])
        for other, distance in obs['distances'].get(pid, {}).items():
            add('DISTANCE', pid, distance, other)
    # Preserve canonical GameWorld event types: LOSE_HP is not DAMAGE.
    # Only public, non-cancelled records become facts.
    for event in obs.get('public_history', []):
        if event['event_type'] in ('DAMAGE', 'LOSE_HP', 'SKILL_ACTIVATE') and not event.get('cancelled'):
            add('EVENT_OCCURRED', event.get('target') or event.get('source') or 'WORLD',
                {'event_type': event['event_type'], 'source': event.get('source'),
                 'target': event.get('target'), 'skill_id': event.get('skill'),
                 'stage': event.get('stage'), 'status': event.get('status')},
                event['event_id'], 'GameWorld.public_history', 'MATCH')
    for action in actions if actions is not None else world.legal_actions(actor):
        add('LEGAL_ACTION', actor, True, action_key(action), 'GameWorld.legal_actions', 'UNTIL_REVISION')
    return ConditionState(actor, obs['revision'], facts)


@dataclass(frozen=True)
class Change:
    key: ConditionKey
    before: Any
    after: Any
    before_exists: bool
    after_exists: bool

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class DependencyEdge:
    action: dict
    prerequisites: tuple[Fact, ...]
    changes: tuple[Change, ...]
    provenance: str = 'GAMEWORLD_SIMULATED_TRANSITION'

    def to_dict(self):
        return {'action': self.action, 'prerequisites': [f.to_dict() for f in self.prerequisites],
                'changes': [c.to_dict() for c in self.changes], 'provenance': self.provenance}


def observe_transition(before, after, action):
    """Describe the concrete branch's changes and directly evidenced prerequisites.

    Changes include legal actions created/removed after settlement. They are
    conditional on the sampled world and response path; they are not universal
    promises or an independent legality oracle.
    """
    if before.actor != after.actor or action['actor'] != before.actor:
        raise ValueError('transition_actor_mismatch')
    legal = ConditionKey('LEGAL_ACTION', before.actor, action_key(action))
    if legal not in before.facts:
        raise ValueError('action_not_in_captured_legal_actions')
    keys = sorted(before.facts.keys() | after.facts.keys())
    changes = []
    for key in keys:
        old, new = before.facts.get(key), after.facts.get(key)
        if old is None or new is None or old.value != new.value:
            changes.append(Change(key, old.value if old else None, new.value if new else None,
                                  old is not None, new is not None))
    prerequisites = [before.facts[legal]]
    phase_key = ConditionKey('CURRENT_PHASE', before.actor)
    if phase_key in before.facts:
        prerequisites.append(before.facts[phase_key])
    params = action['parameters']
    material = ([params['uid']] if isinstance(params.get('uid'), str) else []) + [
        uid for uid in params.get('cards', []) if isinstance(uid, str)]
    for uid in material:
        key = ConditionKey('HAND_CARD', before.actor, uid)
        if key in before.facts:
            prerequisites.append(before.facts[key])
    return DependencyEdge(action, tuple(prerequisites), tuple(changes))


@dataclass(frozen=True)
class Goal:
    kind: str
    subject: str
    operation: str
    value: Any
    qualifier: str = ''

    @property
    def key(self):
        return ConditionKey(self.kind, self.subject, self.qualifier)

    def satisfied(self, exists, value):
        if self.operation == 'EXISTS':
            return exists == self.value
        if not exists:
            return False
        if self.operation == 'EQ':
            return value == self.value
        if self.operation == 'GE':
            return value >= self.value
        if self.operation == 'LE':
            return value <= self.value
        raise ValueError('unsupported_goal_operation')


def actions_for_goal(edges, goal):
    """Return observed actions that made this structured goal newly true."""
    return [edge for edge in edges if any(change.key == goal.key and
            not goal.satisfied(change.before_exists, change.before) and
            goal.satisfied(change.after_exists, change.after) for change in edge.changes)]



def backward_routes(edges, goal, initial, max_steps=3):
    """Find candidate prerequisite chains from observed transitions.

    A chain can combine observations from different sampled branches, so every
    returned route MUST be rechecked against the real/sampled GameWorld. This
    routine is a candidate generator, not a proof of feasibility or a policy.
    """
    routes = []

    def satisfy(target, depth, visiting):
        fact = initial.facts.get(target.key)
        if target.satisfied(fact is not None, fact.value if fact else None):
            return [()]
        if depth <= 0 or target.key in visiting:
            return []
        result = []
        for edge in actions_for_goal(edges, target):
            partial = [()]
            for prerequisite in edge.prerequisites:
                subgoal = Goal(prerequisite.key.kind, prerequisite.key.subject, 'EQ',
                               prerequisite.value, prerequisite.key.qualifier)
                choices = satisfy(subgoal, depth - 1, visiting | {target.key})
                if not choices:
                    partial = []
                    break
                partial = [prefix + choice for prefix in partial for choice in choices]
            for prefix in partial:
                chain = prefix + (edge,)
                if len(chain) <= max_steps and len({action_key(e.action) for e in chain}) == len(chain):
                    result.append(chain)
        return result

    for route in satisfy(goal, max_steps, set()):
        signature = tuple(action_key(edge.action) for edge in route)
        if signature not in {tuple(action_key(edge.action) for edge in previous) for previous in routes}:
            routes.append(route)
    return routes

