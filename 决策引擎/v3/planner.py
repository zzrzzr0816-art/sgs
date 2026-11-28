"""V3 condition-guided, sampled current-turn planner.

All transitions and legality come from GameWorld. This is bounded search, not a
claim of global optimality. Future decisions are grouped by observation so a
continuation cannot use knowledge unavailable to its acting player.
"""
from collections import Counter, defaultdict
from copy import deepcopy
import json
import re
from statistics import mean, pstdev

from 决策引擎.v3.belief import sample_worlds
from 决策引擎.v3.conditions import capture, observe_transition, Goal, actions_for_goal, backward_routes
from 决策引擎.v3.goal_candidates import match_goals
from 世界模型.simulation_copy import branch
from 世界模型.card_models import rule_for


def value_components(world, team):
    """State-value accounting; event metrics are diagnostic, not extra reward."""
    parts = {'terminal': 0.0, 'survival_health': 0.0, 'hand_resources': 0.0,
             'equipment': 0.0, 'wine_opportunity': 0.0, 'phase_restriction': 0.0}
    if world.match_state['ended']:
        winner = world.match_state['winner']
        parts['terminal'] = 0 if winner is None else (1000 if winner == team else -1000)
        return parts
    for pid, p in world.players.items():
        sign = 1 if p.team == team else -1
        if not p.alive:
            parts['survival_health'] -= sign * 30
            continue
        names = Counter(world.effective(uid, 'name', pid)
                        for uid in world.cards_in(pid, '手牌'))
        count = sum(names.values())
        resources = count + min(1, names['桃']) * (1.5 if p.hp <= 2 else .5)
        resources += min(1, names['闪']) * (1 if p.hp <= 2 else .3)
        resources += min(1, names['酒']) * min(1, sum(names[n] for n in ('杀','火杀','雷杀'))) * .5
        equipment = 0.0
        slashes = sum(names[n] for n in ('杀', '火杀', '雷杀'))
        for uid in world.cards_in(pid, '装备区的牌'):
            card_rule = rule_for(world.effective(uid, 'name', pid))
            ops = {node['op'] for node in card_rule.get('equipped_branches', [])}
            equipment += 1.2
            if 'SLASH_LIMIT_UNBOUNDED' in ops:
                equipment += min(2, max(0, slashes - 1)) * .8
            if any(op.startswith(('PREVENT_', 'OPTIONAL_JUDGE_', 'CAP_DAMAGE_')) for op in ops):
                equipment += .6 + (.4 if p.hp <= 2 else 0)
        delayed_cost = 0.0
        if 'JUDGE' in world.phase_profile(pid)['phases']:
            for uid in world.cards_in(pid, '判定区的牌'):
                delay = rule_for(world.effective(uid, 'name', pid)).get('delayed', {})
                effect = delay.get('success', {})
                if effect.get('op') == 'SKIP_PHASE':
                    phase = effect.get('phase')
                    if phase in world.phase_profile(pid)['phases']:
                        delayed_cost += .75 * (1 + .2 * count if phase == 'PLAY' else 1.4)
        # A stored wine state matters only with a remaining attack opportunity.
        wine = .5 * min(1, getattr(p, 'wine_bonus', 0)) if slashes else 0
        parts['survival_health'] += sign * 4 * p.hp
        parts['hand_resources'] += sign * resources
        parts['equipment'] += sign * equipment
        parts['wine_opportunity'] += sign * wine
        parts['phase_restriction'] -= sign * delayed_cost
    return parts


def value(world, team):
    return sum(value_components(world, team).values())


def _pending(world):
    return bool(world._agent_pending or world.pending_uses or world.pending_skills or
                world.pending_draws or world.pending_chains or world.resolution_stack)


def _card_cost(world, actor, action):
    params = action.get('parameters', {})
    ids = params.get('cards') or ([params['uid']] if isinstance(params.get('uid'), str) else [])
    cost = 0
    for uid in ids:
        if uid not in world.cards:
            continue
        name = world.effective(uid, 'name', actor)
        cost += {'桃': 5, '闪': 3, '无懈可击': 3, '酒': 2}.get(name, 1)
    return cost


def choose_window(world, actor, actions, behavior=None):
    """A bounded local policy for response and rule-choice windows.

    It uses only the acting player's cards and action metadata. Responding and
    passing remain distinct choices; low health increases the desire to respond.
    """
    player = world.players[actor]
    rescue = next((a for a in actions if a['type'] == 'RESCUE'), None)
    pass_action = next((a for a in actions if a['type'] == 'PASS'), None)
    if rescue and pass_action:
        target = rescue['parameters']['target']
        if world.players[target].team != player.team:
            return pass_action
        return rescue
    response = next((a for a in actions if a['type'] == 'RESPOND'), None)
    passed = next((a for a in actions if a['type'] == 'PASS'), None)
    obs = world.observe(actor)
    window_id = response['parameters'].get('window_id') if response else None
    window = next((w for w in obs.get('response_windows', [])
                   if w.get('window_id') == window_id and w.get('responder') == actor), {})
    requested = window.get('requested_response')
    if response and passed and requested == '无懈可击':
        event = next((e for e in obs['public_history']
                      if e['event_id'] == window.get('source_event')), {})
        data = event.get('data', {})
        target = data.get('current_target') or event.get('target')
        name = data.get('name')
        if target not in obs['players']:
            return passed
        ally = obs['players'][target]['team'] == player.team
        positive = name in ('无中生有', '桃园结义', '五谷丰登')
        negative = name in ('过河拆桥', '顺手牵羊', '决斗', '南蛮入侵',
                            '万箭齐发', '乐不思蜀', '兵粮寸断', '火攻', '借刀杀人')
        if not ((positive and not ally) or (negative and ally)):
            return passed
    if response and passed and behavior and actor in behavior:
        probability = behavior[actor]['use_given_physical_probability'].get(requested, .75)
        if world.rng.random() >= probability:
            return passed
    def rank(action):
        kind = action['type']
        cost = _card_cost(world, actor, action)
        if kind in ('RESPOND', 'USE_SKILL_CARD'):
            return 4 + (3 if player.hp <= 1 else 0) - .3 * cost
        if kind in ('PASS', 'CANCEL'):
            return 0
        if kind in ('DISCARD', 'SELECT_CARD'):
            uid = action.get('parameters', {}).get('uid')
            if kind == 'SELECT_CARD' and isinstance(uid, str) and uid in world.cards:
                zone, owner, _ = world.locate(uid)
                if owner in world.players and world.players[owner].team != player.team and zone != 'HAND':
                    return 1 + .3 * cost
            return 1 - .3 * cost
        return 1 - .1 * cost
    return max(actions, key=rank)


def settle(world, team, limit=24, behavior=None, trace=None):
    for _ in range(limit):
        if world.match_state['ended'] or not _pending(world):
            return world, True
        for pid in world.seat_order:
            acts = world.legal_actions(pid)
            if acts:
                selected = choose_window(world, pid, acts, behavior)
                if trace is not None:
                    trace.append(selected)
                world = branch(world, selected)
                break
        else:
            return world, False
    return world, False


def _action_key(action):
    return json.dumps([action['type'], action['operation'], action['parameters']],
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _observation_key(world, actor):
    obs = world.observe(actor)
    # Revision is not information about card identities; all remaining fields
    # are player-facing, including observed events and newly drawn own cards.
    obs.pop('revision', None)
    return json.dumps(obs, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _candidate_priority(world, actor, action, focus=None):
    params = action.get('parameters', {})
    uid = params.get('uid')
    name = world.effective(uid, 'name', actor) if isinstance(uid, str) and uid in world.cards else ''
    # Establish search goals from executable card effects and current facts;
    # the actual sampled GameWorld transitions decide the final value.
    rule = rule_for(name) if name else {}
    ops = {effect.get('op') for effect in rule.get('effects', [])}
    own = world.observe(actor)['players'][actor]
    priority = 1.0
    if 'DRAW' in ops:
        priority = 7
    if 'SELECT_CARD' in ops:
        priority = 6
    if 'DAMAGE' in ops:
        priority = 5 if rule.get('target', {}).get('count') == 'AUTO' else 3
    if 'RECOVER' in ops:
        priority = max(priority, 4 if own['hp'] <= 2 else 2)
    if 'EQUIP' in ops:
        priority = max(priority, 3)
    if 'WINE_NEXT_SLASH_BONUS' in ops:
        priority = 4
        attacks = sum(card['name'] in ('杀', '火杀', '雷杀') for card in own.get('hand', []))
        if own['rules']['slash_limit'] is None and attacks >= 2:
            priority = 2
    if action['type'] == 'END_PLAY_PHASE':
        return -1
    targets = params.get('targets') or []
    if targets and targets[0] in world.players and world.players[targets[0]].team != world.players[actor].team:
        if 'DAMAGE' in ops and world.players[targets[0]].hp <= 1:
            priority += 10  # Search possible lethal first; the rollout verifies it.
        priority += .3 + max(0, 4 - world.players[targets[0]].hp) * .1
        if targets[0] == focus:
            priority += .5
    return priority


def strategic_goals(world, actor, focus=None):
    obs = world.observe(actor)
    team = obs['players'][actor]['team']
    goals = []
    for pid, player in obs['players'].items():
        if not player['alive']:
            continue
        if player['team'] != team:
            urgency = 12 if player['hp'] == 1 else (4 if pid == focus else 3)
            goals.append((Goal('HP', pid, 'LE', player['hp'] - 1), urgency))
            for card in player['equipment']:
                goals.append((Goal('EQUIPMENT_CARD', pid, 'EXISTS', False, card['uid']), 4))
        else:
            if player['hp'] < player['max_hp']:
                goals.append((Goal('HP', pid, 'GE', player['hp'] + 1), 8 if player['hp'] <= 1 else 3))
            goals.append((Goal('HAND_COUNT', pid, 'GE', player['hand_count'] + 1), 4))
    return goals


def shortlist(world, actor, actions, limit, focus=None):
    goals = strategic_goals(world, actor, focus)
    matches = match_goals(world, actor, actions, [goal for goal, _ in goals])
    urgency = {goal: weight for goal, weight in goals}
    action_goals = defaultdict(list)
    for match in matches:
        action_goals[match.action['action_id']].append(urgency[match.goal])
    ordered = sorted(actions, key=lambda a: (
        _candidate_priority(world, actor, a, focus) + max(action_goals.get(a['action_id'], [0]))), reverse=True)
    end = next((a for a in actions if a['type'] == 'END_PLAY_PHASE'), None)
    selected = []
    seen = set()
    eligible = [a for a in ordered if a is not end]
    capacity = limit - bool(end)
    for action in eligible:
        uid = action.get('parameters', {}).get('uid')
        name = world.effective(uid, 'name', actor) if isinstance(uid, str) and uid in world.cards else ''
        rule = rule_for(name) if name else {}
        family = tuple(sorted(effect.get('op', '') for effect in rule.get('effects', []))) or (action['type'],)
        if family not in seen:
            selected.append(action)
            seen.add(family)
        if len(selected) >= capacity:
            break
    for action in eligible:
        if len(selected) >= capacity:
            break
        if action not in selected:
            selected.append(action)
    if end is not None:
        selected.append(end)
    return selected


def _sanitize_hypotheses(report, world, actor):
    """Replace all not-currently-visible physical UIDs, including in JSON keys.

    Drawn cards in simulated continuations are hypothetical even if visible to
    the simulated actor. Placeholders are local to this report and never map
    back to a physical identity in its public payload.
    """
    obs = world.observe(actor)
    visible = {card['uid'] for player in obs['players'].values()
               for zone in ('hand', 'equipment', 'judge') for card in player.get(zone, [])}
    visible.update(card['uid'] for card in obs.get('discard_pile', []))
    unknown = set(world.cards) - visible
    if not unknown:
        return report
    pattern = re.compile('|'.join(re.escape(uid) for uid in sorted(unknown, key=len, reverse=True)))
    mapping = {}
    def scrub(value):
        if isinstance(value, str):
            def replace(match):
                uid = match.group()
                if uid not in mapping:
                    mapping[uid] = f'HYPOTHETICAL_CARD_{len(mapping) + 1}'
                return mapping[uid]
            return pattern.sub(replace, value)
        if isinstance(value, list):
            return [scrub(item) for item in value]
        if isinstance(value, tuple):
            return tuple(scrub(item) for item in value)
        if isinstance(value, dict):
            return {scrub(key): scrub(item) for key, item in value.items()}
        return value
    return scrub(report)


class V3Policy:
    name = 'v3_condition_prototype'

    def __init__(self, samples=2, depth=3, beam=4, team_lookahead=True):
        self.samples, self.depth, self.beam = samples, depth, beam
        self.match_plans = {}
        self.team_lookahead = team_lookahead

    def _match_plan(self, world, actor):
        obs = world.observe(actor)
        team = world.players[actor].team
        enemies = [p for p in obs['players'].values() if p['alive'] and p['team'] != team]
        allies = [p for p in obs['players'].values() if p['alive'] and p['team'] == team]
        if not enemies:
            return {'focus': None, 'retain': [], 'invalidates_on': ['MATCH_END']}
        previous = self.match_plans.get(team, {})
        living = {p['player_id'] for p in enemies}
        # Reconsider focus when the board changes; do not require its execution.
        focus = min(enemies, key=lambda p: (p['hp'], p['hand_count'], p['player_id']))['player_id']
        plan = {'focus': focus, 'retain': ['桃'] if any(p['hp'] <= 2 for p in allies) else [],
                'prior_focus': previous.get('focus') if previous.get('focus') in living else None,
                'invalidates_on': ['FOCUS_DEAD', 'BOARD_CHANGE', 'NEW_OBSERVATION']}
        self.match_plans[team] = plan
        return plan

    def _continuation(self, states, actor, team, behavior, remaining, edges):
        groups = defaultdict(list)
        for i, state in enumerate(states):
            if state.match_state['ended'] or _pending(state) or state.phase_state['phase'] != 'PLAY' or state.turn_state['actor'] != actor:
                groups[('terminal', i)].append((i, state))
            else:
                groups[('observation', _observation_key(state, actor))].append((i, state))
        outcomes = [None] * len(states)
        for (kind, _), group in groups.items():
            if kind == 'terminal':
                for i, state in group:
                    outcomes[i] = (value(state, team), [], state)
                continue
            first = group[0][1]
            actions = shortlist(first, actor, first.legal_actions(actor), self.beam)
            before = capture(first, actor)
            best = None
            for action in actions:
                key = _action_key(action)
                children = []
                for i, state in group:
                    lookup = {_action_key(a): a for a in state.legal_actions(actor)}
                    if key not in lookup:
                        break
                    child, complete = settle(branch(state, lookup[key]), team, behavior=behavior)
                    if not complete:
                        break
                    children.append((i, child, lookup[key]))
                if len(children) != len(group):
                    continue
                after = capture(children[0][1], actor)
                edges.append(observe_transition(before, after, children[0][2]))
                if remaining > 1:
                    future = self._continuation([child for _, child, _ in children], actor,
                                                team, behavior, remaining - 1, edges)
                else:
                    future = [(value(child, team), [], child) for _, child, _ in children]
                score = mean(result[0] for result in future)
                if best is None or score > best[0]:
                    best = score, children, future
            if best is None:
                for i, state in group:
                    outcomes[i] = (value(state, team), [], state)
            else:
                for (i, child, action), future in zip(best[1], best[2]):
                    outcomes[i] = (future[0], [action] + future[1], future[2])
        return outcomes

    def _team_horizon(self, world, actor):
        """Search the next ally when a response-consumption setup is live."""
        if not self.team_lookahead:
            return None
        order = world.seat_order
        at = order.index(actor)
        following = next((order[(at + offset) % len(order)] for offset in range(1, len(order))
                          if world.players[order[(at + offset) % len(order)]].alive), None)
        if following is None or world.players[following].team != world.players[actor].team:
            return None
        obs = world.observe(actor)
        own = obs['players'][actor].get('hand', [])
        mate = obs['players'][following].get('hand', [])
        slash = ('杀', '火杀', '雷杀')
        if not (any(c['name'] in slash for c in own) and
                any(c['name'] in slash for c in mate) and
                any(p['team'] != world.players[actor].team and p['hand_count'] for p in obs['players'].values())):
            return None
        return following

    def _team_review(self, worlds, rows, actor, team, mate, behavior, focus, baseline, edges):
        from 决策引擎.v3.team_rollout import rollout
        comparisons = []
        for row in rows:
            states, traces, response_traces = [], [], []
            for sample in worlds:
                responses = []
                child, complete = settle(branch(sample, row['action']), team, behavior=behavior, trace=responses)
                response_traces.append(responses)
                if not complete:
                    break
                future, trace = rollout(child, team, stop_actor=mate, focus=focus,
                                        max_steps=60, behavior=behavior)
                states.append(future)
                traces.append(trace)
            if len(states) != len(worlds) or not all(t['status'] == 'FRIENDLY_PLAY_REACHED' for t in traces):
                row['team_rollout'] = {'completed': False, 'traces': traces}
                continue
            future = self._continuation(states, mate, team, behavior, 1, edges)
            scores = [result[0] - start for result, start in zip(future, baseline)]
            combined = [.65 * current + .35 * later
                        for current, later in zip(row['sample_deltas'], scores)]
            row['team_rollout'] = {'completed': True, 'sample_deltas': scores,
                                   'traces': traces,
                                   'sample_routes': [[row['action']] + response + trace['actions'] + result[1]
                                      for response, trace, result in zip(response_traces, traces, future)]}
            comparisons.append((row, mean(combined) - .15 * pstdev(combined)))
        # Compare alternatives only at the same completed horizon.
        if len(comparisons) == len(rows):
            for row, score in comparisons:
                row['risk_adjusted_value'] = score


    def choose(self, world, actor, actions):
        if len(actions) == 1:
            return actions[0], {'policy': self.name, 'mode': 'ONLY_LEGAL_ACTION'}
        if _pending(world) or world.phase_state['phase'] != 'PLAY' or world.turn_state['actor'] != actor:
            choice = choose_window(world, actor, actions)
            return choice, {'policy': self.name, 'mode': 'LOCAL_WINDOW_POLICY'}
        worlds, belief = sample_worlds(world, actor, self.samples)
        team = world.players[actor].team
        baseline = [value(w, team) for w in worlds]
        behavior = belief['players']
        initial_conditions = capture(world, actor, actions)
        edges = []
        match_plan = self._match_plan(world, actor)
        candidates = shortlist(world, actor, actions, self.beam, match_plan['focus'])
        rows = []
        for action in candidates:
            children = [settle(branch(sample, action), team, behavior=behavior) for sample in worlds]
            if not all(done for _, done in children):
                continue
            states = [child for child, _ in children]
            after_conditions = capture(states[0], actor)
            edges.append(observe_transition(initial_conditions, after_conditions, action))
            continuation = self._continuation(states, actor, team, behavior, self.depth - 1, edges) if self.depth > 1 else [(value(s, team), [], s) for s in states]
            scores = [result[0] - initial for result, initial in zip(continuation, baseline)]
            risk = pstdev(scores)
            components = []
            for sample, result in zip(worlds, continuation):
                before = value_components(sample, team)
                after = value_components(result[2], team)
                components.append({key: after[key] - before[key] for key in before})
            rows.append({'action': action, 'expected_delta': mean(scores),
                         'value_components': {key: mean(item[key] for item in components) for key in components[0]},
                         'risk_adjusted_value': mean(scores) - .15 * risk,
                         'sample_deltas': scores, 'risk_stddev': risk,
                         'sample_routes': [[action] + result[1] for result in continuation]})
        if not rows:
            choice = choose_window(world, actor, actions)
            return choice, {'policy': self.name, 'mode': 'UNRESOLVED_LOCAL_POLICY'}
        mate = self._team_horizon(world, actor)
        if mate:
            self._team_review(worlds, rows, actor, team, mate, behavior,
                              match_plan['focus'], baseline, edges)
        goals = []
        targets = []
        for pid, player in world.observe(actor)['players'].items():
            if not player['alive']:
                continue
            enemy = player['team'] != team
            targets.append(('ENEMY_HP_REDUCTION' if enemy else 'ALLY_HEALTH', pid,
                            Goal('HP', pid, 'LE' if enemy else 'GE',
                                 player['hp'] - 1 if enemy else player['hp'] + 1)))
            if not enemy:
                targets.append(('ALLY_RESOURCE_GAIN', pid,
                                Goal('HAND_COUNT', pid, 'GE', player['hand_count'] + 1)))
            else:
                for card in player['equipment']:
                    targets.append(('ENEMY_EQUIPMENT_REMOVED', pid,
                                    Goal('EQUIPMENT_CARD', pid, 'EXISTS', False, card['uid'])))
        for kind, pid, goal in targets:
            links = actions_for_goal(edges, goal)
            if links:
                goals.append({'goal': kind, 'subject': pid,
                              'enabling_action_ids': [edge.action['action_id'] for edge in links],
                              'backward_routes': [[edge.action for edge in route]
                                  for route in backward_routes(edges, goal, initial_conditions, self.depth)]})
        supported = {route[0]['action_id'] for goal in goals
                     for route in goal['backward_routes'] if route}
        for row in rows:
            root_id = row['action']['action_id']
            matching = [goal for goal in goals if any(route and route[0]['action_id'] == root_id
                                                       for route in goal['backward_routes'])]
            edge = next((edge for edge in edges if edge.action['action_id'] == root_id), None)
            row['condition_goal_supported'] = bool(matching)
            row['plan'] = {
                'goals': [{'kind': goal['goal'], 'subject': goal['subject']} for goal in matching],
                'preconditions': [fact.to_dict() for fact in edge.prerequisites] if edge else [],
                'reserve_direction': match_plan['retain'],
                'contingencies': [{'observed_sample': index, 'route': route,
                                   'outcome_delta': delta}
                                  for index, (route, delta) in enumerate(zip(row['sample_routes'], row['sample_deltas']))],
                'failure_conditions': ['ACTION_NO_LONGER_LEGAL', 'TARGET_OR_RESOURCE_CHANGED',
                                       'RESPONSE_DIFFERS_FROM_SAMPLE'],
                'replan_on': 'AFTER_EACH_ACTUAL_ACTION_OR_PUBLIC_RESULT',
                'status': 'HYPOTHETICAL_NOT_A_FIXED_SCRIPT',
            }
        rows.sort(key=lambda row: (row['risk_adjusted_value'], row['condition_goal_supported']), reverse=True)
        root_goals = strategic_goals(world, actor, match_plan['focus'])
        goal_matches = match_goals(world, actor, candidates, [goal for goal, _ in root_goals])
        report = {'policy': self.name, 'mode': 'SAMPLED_CURRENT_PHASE',
                  'candidate_goal_evidence': [{'action_id': item.action['action_id'],
                      'goal': vars(item.goal), 'evidence': list(item.evidence)} for item in goal_matches],
                  'match_plan': match_plan,
                  'conditions': initial_conditions.to_list(),
                  'observed_dependencies': [edge.to_dict() for edge in edges],
                  'goal_links': goals,
                  'belief': belief, 'rankings': rows, 'candidates_total': len(actions),
                  'candidates_searched': len(candidates), 'depth': self.depth,
                  'limitation': 'Bounded search; team rollout only when its stated setup is present. Dependency edges describe sampled transitions.'}
        report['hypothetical_details'] = 'Routes and transitions are sampled, not observed facts; hidden physical identifiers are masked.'
        return rows[0]['action'], _sanitize_hypotheses(report, world, actor)
