"""Full-width runtime minimax. No provider, beam, family omission or hint fallback.

FIXTURE_COMPLETE_STATE is an explicitly privileged offline diagnostic. The
default PUBLIC_SAMPLES uses only scenarios compatible with the player's public
information. Neither mode asserts optimal play for an unbounded hidden game.
"""
from copy import deepcopy
from dataclasses import dataclass
import json
import time

from .aggressive_resource_search import AggressiveResourceSearch
from .simulation_copy import simulation_world, branch


class SearchIncomplete(RuntimeError):
    def __init__(self, report):
        self.report = report
        super().__init__('maximum_gain_search_incomplete')


class _BudgetExceeded(Exception):
    pass


@dataclass(frozen=True)
class SearchResult:
    value: tuple
    sequence: tuple = ()
    horizon_leaf: bool = False


class MaximumGainSearch:
    def __init__(self, extra_actions=None, samples=3, max_nodes=20000,
                 max_depth=96, max_seconds=None, information_mode='PUBLIC_SAMPLES',
                 hp_weight=4, card_weight=1, finish_discard=True):
        if information_mode not in ('PUBLIC_SAMPLES', 'FIXTURE_COMPLETE_STATE'):
            raise ValueError('invalid_information_mode')
        if min(samples, max_nodes, max_depth, hp_weight, card_weight) < 1 or extra_actions is not None and extra_actions < 0 or max_seconds is not None and max_seconds <= 0:
            raise ValueError('invalid_search_budget_or_objective')
        self.extra_actions, self.samples = extra_actions, samples
        self.max_nodes, self.max_depth, self.max_seconds = max_nodes, max_depth, max_seconds
        self.information_mode = information_mode
        self.hp_weight, self.card_weight, self.finish_discard = hp_weight, card_weight, finish_discard

    def objective(self, world, team):
        terminal = (1 if world.match_state['winner'] == team else -1) if world.match_state['ended'] else 0
        alive = sum(1 if p.team == team else -1 for p in world.players.values() if p.alive)
        hp = sum((1 if p.team == team else -1) * max(0, p.hp) for p in world.players.values() if p.alive)
        cards = sum((1 if world.players[owner].team == team else -1) * len(uids)
                    for (zone, owner, _), uids in world.zones.items()
                    if owner in world.players and world.players[owner].alive and zone in ('HAND', 'EQUIPMENT'))
        return terminal, alive, self.hp_weight * hp + self.card_weight * cards

    @staticmethod
    def pending(world):
        return bool(world._agent_pending or world.resolution_stack or world.pending_uses or world.pending_skills or world.pending_draws or world.pending_chains)

    def cleanup_pending(self, world):
        owner = getattr(world, '_maximum_gain_discard_owner', None)
        return bool(owner and world.players[owner].alive and world.turn_state['actor'] == owner and
                    not (world._last_phase >= 4 and world.phase_state['phase'] is None))

    def apply(self, world, action):
        self._check()
        self.nodes += 1
        result = branch(world, action)
        if action['type'] == 'END_PLAY_PHASE' and self.finish_discard:
            result._maximum_gain_discard_owner = action['actor']
        return result

    def _check(self, depth=None):
        if self.nodes >= self.max_nodes:
            raise _BudgetExceeded('NODE_LIMIT')
        if time.perf_counter() >= self.deadline:
            raise _BudgetExceeded('TIME_LIMIT')
        if depth is not None and depth >= self.max_depth:
            raise _BudgetExceeded('RESOLUTION_DEPTH_LIMIT')

    @staticmethod
    def available(world):
        for pid in world.seat_order:
            actions = world.legal_actions(pid)
            if actions:
                return pid, actions
        return None, []

    def search(self, world, team, extra, actor, depth=0, alpha=None, beta=None):
        if world.match_state['ended']:
            return SearchResult(self.objective(world, team))
        pending = self.pending(world)
        cleanup = self.cleanup_pending(world)
        if not pending and not cleanup:
            if world.phase_state['phase'] != 'PLAY' or world.turn_state['actor'] != actor:
                return SearchResult(self.objective(world, team))
            if extra is not None and extra <= 0:
                return SearchResult(self.objective(world, team), horizon_leaf=True)
        self._check(depth)
        owner, actions = self.available(world)
        if not actions:
            raise RuntimeError('unresolved_nonterminal_without_legal_action')
        maximizing = world.players[owner].team == team
        best = None
        # Ordering is canonical only; all branches remain unless alpha-beta proves
        # that they cannot change this node's minimax result.
        for action in actions:
            child = self.apply(world, action)
            result = self.search(child, team, extra if pending or cleanup or extra is None else extra - 1, actor,
                                 depth + 1, alpha, beta)
            candidate = SearchResult(result.value, (deepcopy(action),) + result.sequence, result.horizon_leaf)
            if best is None or (candidate.value > best.value if maximizing else candidate.value < best.value):
                best = candidate
            if maximizing:
                alpha = best.value if alpha is None else max(alpha, best.value)
            else:
                beta = best.value if beta is None else min(beta, best.value)
            if alpha is not None and beta is not None and alpha >= beta:
                self.alpha_beta_prunes += 1
                break
        return best

    def scenarios(self, world, actor):
        if self.information_mode == 'FIXTURE_COMPLETE_STATE':
            return [simulation_world(world)], {'scope': 'PRIVILEGED_OFFLINE_FIXTURE', 'hidden_information_optimality': False}
        # The existing sampler projects observable constraints before allocating
        # hidden hands/deck; no actual hidden order is used as a scenario.
        for (zone, owner, _), cards in world.zones.items():
            if zone == 'SPECIAL_ZONE' and cards:
                raise ValueError('public_search_special_zone_visibility_not_supported')
        worlds, belief = AggressiveResourceSearch(samples=self.samples).sample_worlds(world, actor, self.samples)
        constraints = self.condition_pending(world, actor, worlds)
        if constraints:
            belief['transaction_constraints'] = constraints
        # Canonical opaque references must resolve in the sampled hand, not via
        # a raw UID cached in the original transaction's mapping.
        from world_model.agent_api import resolve_refs
        for trial in worlds:
            if trial._agent_pending:
                for option in trial._agent_pending['options']:
                    mapping = option.get('mapping', {})
                    for key in list(mapping):
                        reference = json.loads(key)
                        if isinstance(reference, dict) and set(reference) == {'hidden_hand'}:
                            mapping[key] = resolve_refs(trial, reference)
        return worlds, belief

    @staticmethod
    def condition_pending(world, actor, worlds):
        """Preserve facts revealed inside an uncommitted rule transaction.

        A response may already have been publicly played when a later weapon or
        skill choice suspends settlement. Resampling its former hidden hand must
        not remove that declared material or change a revealed judgment.
        """
        if not world._agent_pending:
            return
        committed = {e.event_id for e in world.events}
        frame = world.observe(actor)
        fresh = [e for e in frame['public_history'] if e['event_id'] not in committed and not e.get('cancelled')]
        if any(e['event_type'] == 'SHUFFLE' for e in fresh):
            raise ValueError('pending_revealed_shuffle_conditioning_not_supported')
        fixed_hands = {}
        draw_slots = []; by_parent = {}; judgments = {}
        for event in fresh:
            data = event.get('data', {})
            if event['event_type'] in ('CARD_USE', 'CARD_RESPONSE', 'CARD_PLAY'):
                source = event.get('source')
                cards = data.get('subcards', []) or ([data['card']] if data.get('card') else [])
                for card in cards:
                    uid = card['uid']
                    if source in world.players and world.locate(uid)[:2] == ('HAND', source):
                        fixed_hands.setdefault(source, set()).add(uid)
            if event['event_type'] == 'CARD_MOVE':
                origins = data.get('from_counts', [])
                if origins and all(o['zone'] == 'DRAW_PILE' for o in origins):
                    count = sum(o['count'] for o in origins)
                    cards = [c['uid'] for c in data.get('cards', [])]
                    start = len(draw_slots)
                    draw_slots.extend(cards if len(cards) == count else [None] * count)
                    if event.get('parent_event'):
                        by_parent[event['parent_event']] = list(range(start, start + count))
            if event['event_type'] == 'JUDGMENT' and data.get('revealed_card'):
                judgments[event['event_id']] = data['revealed_card']['uid']
        for event_id, uid in judgments.items():
            indexes = by_parent.get(event_id, [])
            if len(indexes) != 1:
                raise ValueError('pending_judgment_draw_position_unknown')
            draw_slots[indexes[0]] = uid
        all_fixed_hands = set().union(*fixed_hands.values()) if fixed_hands else set()

        def place(trial, destination, uid, index):
            source = trial.locate(uid)
            if source == destination and trial.zones[destination][index] == uid:
                return
            old_index = trial.zones[source].index(uid)
            displaced = trial.zones[destination][index]
            trial.zones[source][old_index] = displaced
            trial.zones[destination][index] = uid

        for trial in worlds:
            for pid, required in fixed_hands.items():
                zone = ('HAND', pid, None)
                for uid in sorted(required):
                    if uid not in trial.zones[zone]:
                        slot = next((i for i, c in enumerate(trial.zones[zone]) if c not in all_fixed_hands), None)
                        if slot is None:
                            raise ValueError('incompatible_declared_response_material')
                        place(trial, zone, uid, slot)
            zone = ('DRAW_PILE', None, None)
            if len(draw_slots) > len(trial.zones[zone]):
                raise ValueError('pending_draw_prefix_exceeds_committed_deck')
            for index, uid in enumerate(draw_slots):
                if uid is not None:
                    place(trial, zone, uid, index)
            flat = [uid for cards in trial.zones.values() for uid in cards]
            if len(flat) != len(set(flat)):
                raise ValueError('sample_card_conservation_failed')
        return {'evidence': 'PUBLIC_UNCOMMITTED_TRANSACTION_EVENTS',
                'declared_hand_materials': {pid: sorted(cards) for pid, cards in fixed_hands.items()},
                'revealed_draw_positions': [{'index': index, 'uid': uid} for index, uid in enumerate(draw_slots) if uid is not None]}

    def choose(self, world, actor):
        started = time.perf_counter()
        self.deadline = started + self.max_seconds if self.max_seconds is not None else float('inf')
        self.nodes = 0; self.alpha_beta_prunes = 0
        team = world.players[actor].team
        actions = world.legal_actions(actor)
        if not actions:
            raise ValueError('no_legal_actions')
        scenarios, belief = self.scenarios(world, actor)
        # Every supplied root must be legal in every compatible scenario. If a
        # transaction exposes an unsupported information constraint, stop rather
        # than use a privileged scenario or drop that candidate.
        for trial in scenarios:
            legal = trial.legal_actions(actor)
            if legal != actions:
                raise ValueError('sampled_root_legal_actions_differ')
        rows = []; failure = None
        try:
            for index, action in enumerate(actions):
                samples = []; plans = []
                for trial in scenarios:
                    before = self.objective(trial, team)
                    result = self.search(self.apply(trial, action), team, self.extra_actions, actor)
                    samples.append(result.value)
                    plans.append({'sequence': [deepcopy(action)] + list(result.sequence),
                                  'initial_value': before, 'final_value': result.value,
                                  'replan_after_each_step': True, 'executable_script': False})
                # Robust root choice: maximize the worst sampled scenario. All
                # candidates use the same scenarios and the same search horizon.
                rows.append({'candidate_index': index, 'action': deepcopy(action),
                             'value': min(samples), 'scenario_values': samples, 'plans': plans})
        except _BudgetExceeded as exc:
            failure = str(exc)
        report = {'schema_version': 'maximum-gain-search/1.0', 'algorithm': 'FULL_WIDTH_RUNTIME_MINIMAX_ALPHA_BETA',
                  'model_api_calls': 0, 'information_mode': self.information_mode,
                  'provenance': 'ALGORITHM_RUNTIME_HYPOTHESES', 'training_eligible': False,
                  'objective': {'comparison': 'LEXICOGRAPHIC', 'order': ['terminal_result', 'living_team_advantage', 'resources'],
                                'hp_weight': self.hp_weight, 'card_weight': self.card_weight},
                  'candidate_scope': 'ALL_CANONICAL_LEGAL_ACTIONS', 'candidate_count': len(actions),
                  'evaluated_candidates': len(rows), 'unevaluated_candidates': len(actions) - len(rows),
                  'extra_actions': self.extra_actions, 'finish_discard': self.finish_discard,
                  'planning_scope': ('CURRENT_PLAY_WINDOW_THROUGH_DISCARD' if world.turn_state['actor'] == actor and world.phase_state['phase'] == 'PLAY'
                                     else 'CURRENT_RESOLUTION_OR_CONTROL_WINDOW') if self.extra_actions is None else 'BOUNDED_ADDITIONAL_ACTIVE_ACTIONS',
                  'scenario_count': len(scenarios), 'scenario_aggregation': 'WORST_SCENARIO',
                  'search_nodes': self.nodes, 'max_nodes': self.max_nodes, 'max_depth': self.max_depth,
                  'alpha_beta_prunes': self.alpha_beta_prunes,
                  'elapsed_ms': round((time.perf_counter() - started) * 1000, 2),
                  'time_budget_is_cooperative': True,
                  'search_complete': failure is None, 'cutoff_reason': failure,
                  'heuristic_fallback': False, 'global_optimum_proven': False,
                  'optimality_scope': 'FIXED_SCENARIOS_AND_SPECIFIED_HORIZON' if failure is None else 'NOT_PROVEN_NO_ACTION_RETURNED',
                  'hidden_information_limit': 'Scenario continuations use perfect information inside each sample; this is not a full information-set game solution.',
                  'hand_belief': belief, 'rankings': rows}
        if failure is not None:
            report['selected_action'] = None
            raise SearchIncomplete(report)
        winner = max(rows, key=lambda row: row['value'])
        report['selected_action'] = deepcopy(winner['action'])
        report['selected_value'] = winner['value']
        report['selected_plans'] = winner['plans']
        report['rankings'] = [{k: v for k, v in row.items() if k != 'plans'} for row in rows]
        return deepcopy(winner['action']), report
