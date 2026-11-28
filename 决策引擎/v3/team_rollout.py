"""Bounded, legal multi-turn rollout for V3 sampled worlds.

Each acting player chooses from its own legal actions and observation.  This
is a lightweight rollout policy, not a prediction of perfect play.  No rules
are reimplemented: GameWorld supplies phase transitions, actions and outcomes.
"""
from copy import deepcopy

from 世界模型.simulation_copy import simulation_world, branch


def _pending(world):
    return bool(world._agent_pending or world.pending_uses or world.pending_skills or
                world.pending_draws or world.pending_chains or world.resolution_stack)


def _card_name(obs, actor, uid):
    for card in obs['players'][actor].get('hand', []):
        if card['uid'] == uid:
            return card.get('effective', {}).get('name', card['name'])
    return None


def _active_score(obs, actor, action, focus):
    kind = action['type']
    if kind == 'END_PLAY_PHASE':
        return 0
    if kind != 'USE_CARD':
        return -1
    params = action['parameters']
    name = _card_name(obs, actor, params.get('uid'))
    targets = params.get('targets') or []
    self_team = obs['players'][actor]['team']
    enemies = [p for p in targets if p in obs['players'] and obs['players'][p]['team'] != self_team]
    allies = [p for p in targets if p in obs['players'] and obs['players'][p]['team'] == self_team]
    if name in ('杀', '火杀', '雷杀', '决斗', '火攻', '过河拆桥', '顺手牵羊', '乐不思蜀', '兵粮寸断'):
        if not enemies or allies:
            return -1
        target = enemies[0]
        target_hp = obs['players'][target]['hp']
        # The focus is merely a team direction. Legality remains the world's.
        return (3 if name in ('杀', '火杀', '雷杀') else 2.7) + (1 if target == focus else 0) + max(0, 4-target_hp)*.15
    if name == '无中生有':
        return 4
    if name == '桃':
        p = obs['players'][actor]
        return 4 if p['hp'] <= 2 else .5
    if name == '酒':
        names = [_card_name(obs, actor, card['uid']) for card in obs['players'][actor].get('hand', [])]
        return 1.5 if any(n in ('杀', '火杀', '雷杀') for n in names) else -1
    # Equipping improves a future opportunity only when this slot is vacant;
    # avoid consuming unidentified resources merely because they are legal.
    card = next((c for c in obs['players'][actor].get('hand', []) if c['uid'] == params.get('uid')), None)
    if card and card.get('category') in ('武器', '防具', '坐骑（-1）', '坐骑（+1）'):
        worn = obs['players'][actor]['equipment']
        return 2 if not any(c['category'] == card['category'] for c in worn) else -1
    return -1


def _window_action(world, actor, actions, behavior):
    # The shared V3 response policy covers response/selection windows. Import
    # lazily to permit planner.py to import this module without a cycle.
    from 决策引擎.v3.planner import choose_window
    return choose_window(world, actor, actions, behavior)


def rollout(world, team, *, stop_actor=None, focus=None, max_steps=100, behavior=None):
    """Return ``(trial, trace)`` at the next chosen friendly PLAY opportunity.

    The initial opportunity is always played, not mistaken for the destination.
    Set stop_actor to target a specific teammate (e.g. P4 turn to P1 PLAY).
    ``trace['actions']`` contains hypothetical entity references: callers must
    sanitize it before exposing it outside a simulated-world diagnostic.
    """
    if max_steps < 1:
        raise ValueError('max_steps_must_be_positive')
    trial = simulation_world(world)
    initial_turn = trial.turn_state['number']
    initial_actor = trial.turn_state['actor']
    path = []
    status = 'STEP_LIMIT'
    for _ in range(max_steps):
        if trial.match_state['ended']:
            status = 'MATCH_ENDED'
            break
        actor = trial.turn_state['actor']
        if (actor and trial.turn_state['number'] != initial_turn and
                trial.phase_state['phase'] == 'PLAY' and not _pending(trial) and
                trial.players[actor].team == team and (stop_actor is None or actor == stop_actor)):
            status = 'FRIENDLY_PLAY_REACHED'
            break
        available = None
        for pid in trial.seat_order:
            actions = trial.legal_actions(pid)
            if actions:
                available = (pid, actions)
                break
        if available is None:
            status = 'NO_LEGAL_ACTION'
            break
        pid, actions = available
        if len(actions) == 1:
            chosen = actions[0]
        elif not _pending(trial) and trial.phase_state['phase'] == 'PLAY' and trial.turn_state['actor'] == pid:
            obs = trial.observe(pid)
            chosen = max(actions, key=lambda action: _active_score(obs, pid, action, focus))
        else:
            chosen = _window_action(trial, pid, actions, behavior)
        path.append(deepcopy(chosen))
        trial = branch(trial, chosen)
    # Reaching the boundary on the final allowed step is still completion.
    actor = trial.turn_state['actor']
    if (status == 'STEP_LIMIT' and actor and trial.turn_state['number'] != initial_turn and
            trial.phase_state['phase'] == 'PLAY' and not _pending(trial) and
            trial.players[actor].team == team and (stop_actor is None or actor == stop_actor)):
        status = 'FRIENDLY_PLAY_REACHED'
    if trial.match_state['ended']:
        status = 'MATCH_ENDED'
    return trial, {'status': status, 'truncated': status in ('STEP_LIMIT', 'NO_LEGAL_ACTION'),
                   'steps': len(path), 'start_turn': initial_turn, 'start_actor': initial_actor,
                   'end_turn': trial.turn_state['number'], 'end_actor': actor,
                   'focus': focus, 'actions': path,
                   'information': 'HYPOTHETICAL_WORLD_PATH_REQUIRES_SANITIZATION'}
