"""Run V3 against OLD and V2 on mirrored, seeded 2v2 vanilla games.

Example: python -X utf8 -m scripts.v3_match_benchmark --seeds 10 --output 输出报告/v3_matches.json
No failed/unfinished game is counted as a draw or as a win.  This driver does
not substitute an old policy on V3/V2 failure; it records the failure and stops.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean
from time import perf_counter

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.core.config import default_config
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine
from 决策引擎.v2.vanilla_test.vanilla_roster import (
    VANILLA_TEMPLATES, build_model_root, empty_catalog, verify_isolation,
)
from 决策引擎.v2.verification.behavior import BehaviorCollector
from 决策引擎.v2.verification.matchups import _start_match, wilson_interval
from 决策引擎.v3 import V3Policy
from 世界模型 import GameWorld

A = ('P1', 'P4')
B = ('P2', 'P3')


def percentile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    return values[max(0, __import__('math').ceil(len(values) * fraction) - 1)]


def tasks(seeds, first_seed, opponents=('OLD', 'V2')):
    return [{'seed': first_seed + n, 'opponent': opponent, 'v3_seats': list(seats)}
            for opponent in opponents for n in range(seeds) for seats in (A, B)]



def event_metrics(world):
    """Count committed event facts; no inferred conversion or skill benefit.

    Card gains are counted by applied CARD_MOVE instances, and draw quantities
    use actual `drawn`, not the requested count.  A card use's visible causal
    outcomes are reported separately, never treated as exhaustive effectiveness.
    """
    rows = {pid: {'card_use_own_turn': 0, 'card_use_other_turn': 0,
                  'response': 0, 'dying_rescue': 0, 'physical_materials': 0,
                  'damage_enemy': 0, 'damage_ally': 0, 'damage_self': 0,
                  'damage_by_nature': {}, 'hp_loss_received': 0,
                  'heal_self': 0, 'heal_ally': 0, 'heal_enemy': 0,
                  'cards_drawn': 0, 'initial_cards_dealt': 0, 'cards_gained_other': 0,
                  'skill_activations': 0, 'skill_ids': {},
                  'uses_with_observed_causal_outcome': 0,
                  'uses_without_observed_causal_outcome': 0}
            for pid in world.players}
    events = {e.event_id: e for e in world.events}
    actor = None
    uses = {}
    outcomes = set()
    for event in world.events:
        data = event.payload or {}
        if event.cancelled or event.status != 'RESOLVED':
            continue
        kind, source, target = event.event_type, event.source, event.target
        if kind == 'TURN_START':
            actor = source
        if kind in ('CARD_USE', 'CARD_RESPONSE') and source in rows:
            # PASS may generate a CARD_RESPONSE with no card; it is not a use.
            if not data.get('name'):
                continue
            row = rows[source]
            if kind == 'CARD_RESPONSE':
                row['response'] += 1
            elif data.get('context') == 'dying_rescue':
                row['dying_rescue'] += 1
            elif source == actor:
                row['card_use_own_turn'] += 1
            else:
                row['card_use_other_turn'] += 1
            row['physical_materials'] += len(data.get('subcards') or ([event.card] if event.card else []))
            uses[event.event_id] = source
        if kind == 'DAMAGE' and source in rows and target in world.players and not data.get('history_only'):
            amount = int(data.get('final_amount') or 0)
            relation = ('self' if source == target else
                        'ally' if world.players[source].team == world.players[target].team else 'enemy')
            rows[source]['damage_' + relation] += amount
            nature = data.get('nature', 'NORMAL')
            nature_counts = rows[source]['damage_by_nature']
            nature_counts[nature] = nature_counts.get(nature, 0) + amount
        elif kind == 'HP_CHANGE' and target in rows and data.get('reason') == 'lose_hp':
            rows[target]['hp_loss_received'] += max(0, -int(data.get('actual_delta') or 0))
        elif kind == 'RECOVER' and source in rows and target in world.players:
            amount = int(data.get('actual_amount') or 0)
            relation = ('self' if source == target else
                        'ally' if world.players[source].team == world.players[target].team else 'enemy')
            rows[source]['heal_' + relation] += amount
        elif kind == 'DRAW' and target in rows:
            parent = events.get(event.parent_event)
            key = 'initial_cards_dealt' if parent and parent.event_type == 'MATCH_START' else 'cards_drawn'
            rows[target][key] += len(data.get('drawn') or [])
        elif kind == 'CARD_MOVE':
            dest = data.get('to') or ()
            if len(dest) >= 2 and dest[0] == 'HAND' and dest[1] in rows and data.get('reason') != 'draw':
                rows[dest[1]]['cards_gained_other'] += len(data.get('cards') or [])
        elif kind == 'SKILL_ACTIVATE' and source in rows:
            rows[source]['skill_activations'] += 1
            skill = event.skill or 'UNKNOWN'
            ids = rows[source]['skill_ids']
            ids[skill] = ids.get(skill, 0) + 1
        # Only observable effects; absence cannot prove a wasted card (e.g.
        # damage prevented by a response). CARD_MOVE costs are excluded.
        effect = (kind == 'DAMAGE' and int(data.get('final_amount') or 0) > 0 or
                  kind == 'RECOVER' and int(data.get('actual_amount') or 0) > 0 or
                  kind == 'DRAW' and bool(data.get('drawn')) or
                  kind == 'CARD_MOVE' and data.get('reason') in ('discard', 'gain', 'steal', 'transfer') or
                  kind == 'EQUIP')
        if effect:
            parent = event.parent_event
            visited = set()
            while parent and parent not in visited and parent in events:
                visited.add(parent)
                if parent in uses:
                    outcomes.add(parent)
                    break
                parent = events[parent].parent_event
    for use_id, pid in uses.items():
        key = ('uses_with_observed_causal_outcome' if use_id in outcomes else
               'uses_without_observed_causal_outcome')
        rows[pid][key] += 1
    return {'seats': rows,
            'limitations': ['Observed causal outcomes are a lower bound, not hand conversion rate; response prevention and delayed effects may be absent.',
                            'Skill activations are counted, but skill benefit attribution is not computed.',
                            'Counters cover resolved noncancelled events only; interrupted events are excluded.']}

def play_game(task, model_root, max_steps=1500, max_rounds=10,
              v3_samples=2, v3_depth=2, v3_beam=4):
    seed = task['seed']
    adapter = SimulatorAdapter()
    world = GameWorld(list(VANILLA_TEMPLATES), seed=seed, model_root=str(model_root))
    world.max_rounds = max_rounds
    _start_match(adapter, world)
    v3_seats = set(task['v3_seats'])
    v3 = V3Policy(samples=v3_samples, depth=v3_depth, beam=v3_beam)
    v2 = MinimalDecisionEngine(adapter, default_config(), seed=seed,
                               particle_count=2, skill_catalog=empty_catalog())
    collector = BehaviorCollector(
        world, v3_seats, hand_of=lambda seat: world.cards_in(seat, '手牌'),
        character_of=lambda seat: str(world.players[seat].character.template_id),
        name_of=lambda uid: world.cards[uid].printed_name if uid in world.cards else '')
    times = {'V3': [], task['opponent']: []}
    counts = Counter()
    errors = []
    selected_trace = []
    started = perf_counter()
    steps = 0
    reason = None
    while not adapter.is_terminal(world) and steps < max_steps:
        acted = False
        for pid in world.seat_order:
            legal = adapter.raw_actions(world, pid)
            if not legal:
                continue
            acted = True
            side = 'V3' if pid in v3_seats else task['opponent']
            collector.before_step(world, pid, legal)
            try:
                if len(legal) == 1:
                    action, report = legal[0], None
                else:
                    t0 = perf_counter()
                    if side == 'V3':
                        action, report = v3.choose(world, pid, legal)
                    elif side == 'V2':
                        action, report = v2.decide(world, pid)
                    else:
                        action, report = choose_action(world.observe(pid), legal)
                    times[side].append((perf_counter() - t0) * 1000)
                    counts[side + '_decisions'] += 1
                    if side == 'V3' and isinstance(report, dict):
                        counts['v3_mode_' + str(report.get('mode', 'unknown'))] += 1
                    if side == 'V2' and isinstance(report, dict):
                        diagnostics = (report.get('search') or {}).get('diagnostics') or {}
                        counts['v2_rule_errors'] += int(diagnostics.get('ruleErrors') or 0)
                if action not in legal:
                    counts[side + '_illegal'] += 1
                    raise ValueError('policy_returned_illegal_action')
                selected_trace.append({'seat': pid, 'policy': side, 'type': action['type'],
                                       'action_id': action['action_id']})
                world.step(action)
                collector.after_step(world, pid)
                steps += 1
            except Exception as exc:
                errors.append({'seat': pid, 'policy': side, 'type': type(exc).__name__,
                               'message': str(exc)})
                reason = 'ERROR'
            break
        if errors:
            break
        if not acted:
            reason = 'NO_LEGAL_ACTION'
            break
    terminal = adapter.is_terminal(world)
    winner = world.match_state.get('winner')
    if terminal:
        reason = 'WIN' if winner in (0, 1) else 'TERMINAL_DRAW'
    elif reason is None:
        reason = 'STEP_LIMIT'
    v3_team = 0 if v3_seats == set(A) else 1
    rounds = max((int((e.payload or {}).get('round_number') or 0)
                  for e in world.events if e.event_type == 'TURN_START'), default=0)
    behavior = collector.finish(rounds)
    return {'seed': seed, 'opponent': task['opponent'], 'v3_seats': sorted(v3_seats),
            'lineup': list(VANILLA_TEMPLATES), 'steps': steps, 'rounds': rounds,
            'terminal': terminal, 'end_reason': reason, 'winner_team': winner,
            'v3_win': (winner == v3_team if winner in (0, 1) else None),
            'errors': errors, 'counts': dict(counts),
            'decision_ms': {side: {'count': len(values), 'mean': mean(values) if values else None,
                                    'p95': percentile(values, .95), 'max': max(values) if values else None}
                            for side, values in times.items()},
            'elapsed_s': perf_counter() - started,
            'configuration': {'v3_samples': v3_samples, 'v3_depth': v3_depth,
                              'v3_beam': v3_beam, 'v2_particle_count': 2,
                              'v2_config': 'default_config', 'max_steps': max_steps,
                              'max_rounds': max_rounds,
                              'instances': 'one V3 and one V2 per game; shared by teammates',
                              'decision_timeout': 'none; >10s counted, not interrupted'},
            'decisions_over_10s': {side: sum(ms > 10000 for ms in values)
                                   for side, values in times.items()},
            'behavior': behavior, 'event_metrics': event_metrics(world),
            'world_match_end': next(((e.payload or {}).get('reason') for e in reversed(world.events)
                                     if e.event_type == 'MATCH_END'), None),
            'behavior_v01': world.behavior_summary(), 'isolation_problems': verify_isolation(world),
            'final_state': {'hp': {pid: p.hp for pid, p in world.players.items()},
                            'hand_counts': {pid: len(world.cards_in(pid, '手牌')) for pid in world.players}},
            'action_trace': selected_trace}


def summarize(games):
    result = {}
    for opponent in sorted({game['opponent'] for game in games}):
        group = [game for game in games if game['opponent'] == opponent]
        wins = sum(game['v3_win'] is True for game in group)
        losses = sum(game['v3_win'] is False for game in group)
        reasons = Counter(game['end_reason'] for game in group)
        terminal = [game for game in group if game['terminal']]
        pairs = []
        for seed in sorted({game['seed'] for game in group}):
            same_seed = [game for game in group if game['seed'] == seed]
            a = next((game for game in same_seed if set(game['v3_seats']) == set(A)), None)
            b = next((game for game in same_seed if set(game['v3_seats']) == set(B)), None)
            if a is not None and b is not None:
                pairs.append({'seed': seed, 'a_end_reason': a['end_reason'],
                              'a_v3_win': a['v3_win'], 'b_end_reason': b['end_reason'],
                              'b_v3_win': b['v3_win'],
                              'both_terminal': a['terminal'] and b['terminal']})
        result[opponent] = {'games': len(group), 'wins': wins, 'losses': losses,
                            'terminal_draws': reasons['TERMINAL_DRAW'],
                            'unfinished': sum(not game['terminal'] for game in group),
                            'terminal_rate': len(terminal) / len(group) if group else None,
                            'end_reasons': dict(reasons),
                            'win_rate_decisive_only': wins / (wins + losses) if wins + losses else None,
                            'terminal_score_draw_half': ((wins + .5 * reasons['TERMINAL_DRAW']) / len(terminal)
                                                         if terminal else None),
                            'wilson_decisive_only': wilson_interval(wins, wins + losses),
                            'mirrored_pairs': pairs}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seeds', type=int, default=10)
    parser.add_argument('--first-seed', type=int, default=20261200)
    parser.add_argument('--opponents', nargs='+', choices=('OLD', 'V2'), default=['OLD', 'V2'])
    parser.add_argument('--max-steps', type=int, default=1500)
    parser.add_argument('--max-rounds', type=int, default=10)
    parser.add_argument('--samples', type=int, default=2)
    parser.add_argument('--depth', type=int, default=2)
    parser.add_argument('--beam', type=int, default=4)
    parser.add_argument('--output', type=Path, default=Path('输出报告/v3_matches.json'))
    args = parser.parse_args()
    root = build_model_root()
    games = []
    for task in tasks(args.seeds, args.first_seed, args.opponents):
        row = play_game(task, root, args.max_steps, args.max_rounds,
                        args.samples, args.depth, args.beam)
        games.append(row)
        print(json.dumps({key: row[key] for key in ('seed', 'opponent', 'v3_seats',
                                                    'end_reason', 'steps', 'v3_win', 'elapsed_s')},
                         ensure_ascii=False), flush=True)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({'schema': 'v3-matches/1.0', 'args': vars(args) | {'output': str(args.output)},
                                          'summary': summarize(games), 'games': games,
                                          'limitations': ['Simulation only; terminal draws excluded from decisive win rate.',
                                                          'BehaviorCollector labels V2 as V3 side and OLD as opponent side; these are collector labels.',
                                                          'BehaviorCollector and BehaviorStats have documented attribution limitations; event_metrics provides independently counted facts.',
                                                          'No hard per-decision timeout: decisions over 10 seconds are counted, not interrupted.',
                                                          'Fixed seed shares initial state; later random draws may diverge after different actions.']},
                                         ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
