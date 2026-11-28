"""2v2 self-play win-rate harness over the local rule world.

Pure local algorithm. No network, no model provider. Read-only over
world_model/ and decision_engine/; every artifact lives under this directory.

Two independent knobs:
  * the policy each of the two teams uses (TeamPolicy, mirroring the real
    screen_bridge pairing where seat 2/3 devices run the assistant);
  * the lineup and seed.

The harness mirrors scripts/run_aggressive_algorithm_match.py: it asks every
seat in turn for legal actions and steps the world, so an assistant team plays
its own choices while the opponent team plays its own policy.
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from world_model import GameWorld  # noqa: E402
from decision_engine.offline_guard import no_network  # noqa: E402

# P1/P4 are one team, P2/P3 the other (see GameWorld team assignment).
TEAM_SEATS = ((0, 3), (1, 2))
DEFAULT_LINEUP = ('标/虎/张飞', '标/主/孙权', '标/虎/赵云', '标/主/刘备')
MAX_STEPS = 4000


class PolicyError(RuntimeError):
    pass


class RandomPolicy:
    """Uniform legal choice; the calibrated floor for the lineup."""

    name = 'random'

    def __init__(self, seed=0):
        import random
        self.rng = random.Random(seed)
        self.steps = 0

    def choose(self, world, player, actions):
        self.steps += 1
        return self.rng.choice(actions), None


class KeepPolicy:
    """Never voluntarily spend anything: end phases, pass, decline choices.

    A cheap baseline that measures how much of a win rate comes from simply
    not wasting resources. Reachable only through the public action surface.
    """

    name = 'keep'

    def __init__(self):
        self.steps = 0

    def choose(self, world, player, actions):
        self.steps += 1
        preference = ('END_PLAY_PHASE', 'PASS', 'ADVANCE_PHASE', 'END_TURN', 'CONTINUE')
        for kind in preference:
            for action in actions:
                if action['type'] == kind:
                    if kind == 'PASS':
                        params = action['parameters']
                        # Dying passes are mandatory-ish; declining a card effect is fine.
                        if params.get('uid', 'x') is None or params.get('window_id'):
                            return action, None
                        continue
                    return action, None
        # Forced: discard, rescue, or a lone legal action. Pick cheaply.
        return actions[0], None


class PlayPolicyPolicy:
    """decision_engine.play_policy.choose_action (heuristic, all legal actions)."""

    name = 'play_policy'

    def __init__(self):
        from decision_engine.play_policy import choose_action
        self._choose = choose_action
        self.steps = 0

    def choose(self, world, player, actions):
        self.steps += 1
        observation = world.observe(player)
        try:
            selected, packet = self._choose(observation, actions)
        except ValueError as error:
            raise PolicyError('play_policy: ' + str(error)) from None
        return selected, packet


class SearchPolicy:
    """Wraps AggressiveResourceSearch / FastFocusSearch / MaximumGainSearch."""

    def __init__(self, name, **kwargs):
        self.name = name
        self.kwargs = kwargs
        if name == 'fast_focus':
            from decision_engine.fast_focus_search import FastFocusSearch
            self._algo = FastFocusSearch(**kwargs)
        elif name == 'resource':
            from decision_engine.aggressive_resource_search import AggressiveResourceSearch
            self._algo = AggressiveResourceSearch(**kwargs)
        elif name == 'maximum':
            from decision_engine.maximum_gain_search import MaximumGainSearch
            self._algo = MaximumGainSearch(**kwargs)
        else:
            raise ValueError('unknown search policy ' + name)
        self.steps = 0
        self.native_decisions = 0
        self.total_ms = 0.0

    def root_actions(self, world, player):
        getter = getattr(self._algo, 'root_actions', None)
        return getter(world, player) if getter else world.legal_actions(player)

    def choose(self, world, player, actions):
        self.steps += 1
        started = time.perf_counter()
        try:
            selected, report = self._algo.choose(world, player)
        except Exception as error:  # SearchIncomplete, TimeoutError, ...
            raise PolicyError(self.name + ': ' + type(error).__name__ + ': ' + str(error)[:200]) from None
        self.total_ms += (time.perf_counter() - started) * 1000
        self.native_decisions += 1
        return selected, report


POLICIES = {
    'team_focus_v1': lambda **kw: __import__('decision_engine.team_focus_policy',fromlist=['TeamFocusPolicy']).TeamFocusPolicy(),
    'random': lambda **kw: RandomPolicy(seed=kw.get('seed', 0)),
    'keep': lambda **kw: KeepPolicy(),
    'play_policy': lambda **kw: PlayPolicyPolicy(),
    'fast_focus': lambda **kw: SearchPolicy('fast_focus', **{k: v for k, v in kw.items() if k in ('decision_ms', 'max_root_candidates')}),
    'resource': lambda **kw: SearchPolicy('resource', **{k: v for k, v in kw.items() if k in ('samples', 'extra_actions', 'max_nodes', 'representatives', 'beam')}),
    'maximum': lambda **kw: SearchPolicy('maximum', **{k: v for k, v in kw.items() if k in ('samples', 'max_nodes', 'extra_actions', 'max_seconds', 'information_mode')}),
}


def build(name, **kwargs):
    if name not in POLICIES:
        raise ValueError('unknown policy ' + name)
    return POLICIES[name](**kwargs)


def play_match(team_policies, lineup=DEFAULT_LINEUP, seed=17, step_budget=MAX_STEPS,
               progress=None):
    """team_policies: (policy_for_seats_P1P4, policy_for_seats_P2P3)."""
    policy_by_player = {}
    for team_index, seats in enumerate(TEAM_SEATS):
        for seat in seats:
            policy_by_player['P%d' % (seat + 1)] = team_policies[team_index]
    with no_network() as network:
        if network.get('network') not in (None, 'disabled', False) and network:
            if str(network).lower() not in ('disabled', 'none', 'false'):
                raise PolicyError('network guard did not disable access: %r' % (network,))
        world = GameWorld(list(lineup), seed=seed)
        steps = 0
        errors = []
        started = time.perf_counter()
        for _ in range(step_budget):
            if world.match_state['ended']:
                break
            chosen = None
            for player in world.seat_order:
                actions = world.legal_actions(player)
                if not actions:
                    continue
                policy = policy_by_player[player]
                root = getattr(policy, 'root_actions', None)
                offered = root(world, player) if root else actions
                if not offered:
                    offered = actions
                if len(offered) == 1:
                    chosen = (player, offered[0], 'ONLY_LEGAL_ACTION', None)
                else:
                    try:
                        action, report = policy.choose(world, player, offered)
                    except PolicyError as error:
                        errors.append({'step': steps, 'player': player, 'error': str(error)})
                        chosen = None
                        break
                    chosen = (player, action, 'POLICY', report)
                break
            if chosen is None:
                if errors:
                    break
                raise PolicyError('nonterminal state has no legal action at step %d' % steps)
            player, action, driver, report = chosen
            world.step(action)
            steps += 1
            if progress and steps % progress == 0:
                print(json.dumps({'steps': steps, 'turn': world.turn_state['number'],
                                  'ended': world.match_state['ended']}), flush=True)
        elapsed = round(time.perf_counter() - started, 3)
    winner = world.match_state['winner']
    return {
        'lineup': list(lineup), 'seed': seed,
        'status': 'COMPLETED' if world.match_state['ended'] else 'ABORTED',
        'winner_team': winner,
        'winner_seats': [TEAM_SEATS[winner][0] + 1, TEAM_SEATS[winner][1] + 1] if winner is not None else None,
        'steps': steps, 'turns': world.turn_state['number'], 'elapsed_s': elapsed,
        'errors': errors,
        'final_hp': {p: [world.players[p].hp, world.players[p].alive] for p in world.seat_order},
    }


def main():
    parser = argparse.ArgumentParser(description='2v2 self-play win-rate harness (local algorithms only)')
    parser.add_argument('--team-a', default='play_policy')
    parser.add_argument('--team-b', default='play_policy')
    parser.add_argument('--games', type=int, default=1)
    parser.add_argument('--seed', type=int, default=17)
    parser.add_argument('--lineup', nargs=4, default=list(DEFAULT_LINEUP))
    parser.add_argument('--progress', type=int, default=0)
    parser.add_argument('--decision-ms', type=int, default=None)
    parser.add_argument('--output', default=None)
    args = parser.parse_args()
    a = build(args.team_a, decision_ms=args.decision_ms or 1000)
    b = build(args.team_b, decision_ms=args.decision_ms or 1000)
    rows = []
    for index in range(args.games):
        row = play_match((a, b), lineup=args.lineup, seed=args.seed + index, progress=args.progress)
        rows.append(row)
        print(json.dumps({'game': index, 'seed': row['seed'], 'status': row['status'],
                          'winner_team': row['winner_team'], 'steps': row['steps'],
                          'turns': row['turns'], 'elapsed_s': row['elapsed_s'],
                          'errors': row['errors'][:1]}, ensure_ascii=True), flush=True)
    if args.output:
        Path(args.output).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
