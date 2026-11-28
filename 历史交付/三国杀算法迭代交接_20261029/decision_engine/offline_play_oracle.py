"""Independent bounded minimax of actual runtime settlement, for fixtures only.

This oracle intentionally uses fixture ground truth. It must never be included in
an agent packet, and its answer is not a belief-state or win-rate label.
"""
from copy import deepcopy


def resource_value(world, team):
    terminal = (1 if world.match_state['winner'] == team else -1) if world.match_state['ended'] else 0
    alive = sum((1 if p.team == team else -1) for p in world.players.values() if p.alive)
    hp = sum((1 if p.team == team else -1) * max(0, p.hp) for p in world.players.values() if p.alive)
    cards = sum((1 if world.players[owner].team == team else -1) * len(uids)
                for (zone, owner, _), uids in world.zones.items()
                if owner in world.players and world.players[owner].alive and zone in ('HAND', 'EQUIPMENT'))
    return terminal, alive, 4 * hp + cards


class SettlementOracle:
    def __init__(self, max_nodes=4000, max_depth=48):
        self.max_nodes, self.max_depth = max_nodes, max_depth
        self.nodes = 0
        self.truncated = False

    def pending(self, world):
        return bool(world._agent_pending or world.resolution_stack or world.pending_uses or world.pending_skills or world.pending_chains)

    def branch(self, world, team, extra, actor, depth=0):
        if world.match_state['ended']:
            return resource_value(world, team), [], world
        if depth >= self.max_depth or self.nodes >= self.max_nodes:
            self.truncated = True
            return resource_value(world, team), [], world
        pending = self.pending(world)
        if not pending and (extra == 0 or world.phase_state['phase'] != 'PLAY'):
            return resource_value(world, team), [], world
        owner = None; options = []
        for pid in world.seat_order:
            options = world.legal_actions(pid)
            if options:
                owner = pid; break
        if owner is None:
            return resource_value(world, team), [], world
        if not pending and owner != actor:
            return resource_value(world, team), [], world
        outcomes = []
        for action in options:
            if self.nodes >= self.max_nodes:
                self.truncated = True; break
            child = deepcopy(world); child._disposable_search_branch = True
            self.nodes += 1
            child.step(action)
            value, tail, leaf = self.branch(child, team, extra if pending else extra - 1, actor, depth + 1)
            outcomes.append((value, [action] + tail, leaf))
        if not outcomes:
            return resource_value(world, team), [], world
        return (max if world.players[owner].team == team else min)(outcomes, key=lambda result: result[0])

    def evaluate(self, initial, actor, extra_actions=0):
        team = initial.players[actor].team
        results = []
        for action in initial.legal_actions(actor):
            self.nodes = 0; self.truncated = False
            child = deepcopy(initial); child._disposable_search_branch = True
            child.step(action); self.nodes += 1
            value, path, leaf = self.branch(child, team, extra_actions, actor)
            results.append({'action': action, 'value': value, 'principal_variation': [action] + path,
                            'complete': not self.truncated, 'nodes': self.nodes,
                            'leaf_digest': leaf.digest()})
        return results


def verify_case(case, chooser):
    initial = case['world']; actor = case['actor']; before = initial.digest()
    actions = initial.legal_actions(actor)
    choice, packet = chooser(initial.observe(actor), actions)
    oracle = SettlementOracle()
    rows = oracle.evaluate(initial, actor, case.get('extra_actions', 0))
    selected = next(r for r in rows if r['action'] == choice)
    complete = all(r['complete'] for r in rows)
    best = max(r['value'] for r in rows)
    # Replay the principal variation through public step, never force a consequence.
    replay_world = deepcopy(initial)
    for action in selected['principal_variation']:
        replay_world.step(action)
    replay_equal = replay_world.digest() == replay_world.replay().digest() == selected['leaf_digest']
    assert initial.digest() == before
    return {'case_id': case['case_id'], 'selected_action': choice, 'selected_value': selected['value'],
            'best_value': best, 'missed_high_value': selected['value'] < best if complete else None,
            'complete': complete, 'replay_equal': replay_equal, 'candidate_count': len(rows),
            'nodes': sum(r['nodes'] for r in rows), 'oracle_rows': rows,
            'evaluation': packet}
