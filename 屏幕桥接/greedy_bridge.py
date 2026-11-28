"""Link screen facts to the temporary greedy pilot and back to UI clicks.

The recognition side only guarantees visible facts: stage, hand, four-seat HP
and relationship, prompt and buttons. This module turns those facts into a
stable ``sgs-screen-game-view/1.0`` and wraps the pilot's next UI intent as
``sgs-action-plan/1.0``. It never invents hidden cards, generals or equipment.
"""
from __future__ import annotations

from datetime import datetime, timezone

SCREEN_VIEW_SCHEMA = 'sgs-screen-game-view/1.0'
ACTION_PLAN_SCHEMA = 'sgs-action-plan/1.0'
SEATS = {'TOP': 'P1', 'LEFT': 'P2', 'SELF': 'P3', 'RIGHT': 'P4'}
STEP_ORDER = {'SELECT_CARD': 1, 'SELECT_TARGET': 2, 'CONFIRM': 3,
              'END_PHASE': 1, 'KEEP_HAND': 1, 'PASS': 1,
              'SELECT_GENERAL_CARD': 1, 'CONFIRM_GENERAL': 2, 'PICK_CARD': 1,
              'BACK_ROOM': 1, 'START_GAME': 1}


def _now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='milliseconds')


def build_game_view(frame):
    """Only visible screen facts; every missing field is listed in unknowns."""
    unknowns = []
    board = frame.get('board') or {}
    players = []
    for role, player_id in SEATS.items():
        row = board.get(role) or {}
        hp = row.get('hp')
        relationship = row.get('relationship') or 'UNKNOWN'
        if hp is None:
            unknowns.append(f'{player_id}.hp')
        if role != 'SELF' and relationship == 'UNKNOWN':
            unknowns.append(f'{player_id}.relationship')
        players.append({
            'player_id': player_id,
            'seat_role': role,
            'general_name': row.get('general_name'),
            'general_id': row.get('general_id'),
            'hp': hp,
            **{field: row.get(field) for field in
               ('max_hp','armor','hand_count','marks','equipment','judge_zone','alive',
                'virtual_equipment','skill_labels')},
            'relationship': relationship,
            'team': 0 if relationship in ('SELF', 'ALLY') else 1 if relationship == 'ENEMY' else None,
            'center': row.get('target'),
        })
    hand = []
    for index, card in enumerate(frame.get('hand') or []):
        hand.append({
            'uid': f'P3:hand:{index}',
            'name': card.get('name'),
            'suit': card.get('suit'),
            'rank': card.get('rank'),
            'selected': bool(card.get('selected')),
            'status': card.get('status'),
            'identity_status': card.get('identity_status'),
            'candidates': card.get('alternatives') or [],
            'world_candidates': card.get('world_candidates') or [],
            'name_error': card.get('name_error'),
            'name_margin': card.get('name_margin'),
            'left': card.get('left'),
            'top': card.get('top'),
            'center': card.get('center'),
        })
    if not frame.get('hand_complete'):
        unknowns.append('P3.hand.complete')
    if frame.get('own_max_hp') is None:
        unknowns.append('P3.max_hp')
    if any(not player['general_id'] for player in players):
        unknowns.append('players.general')
    for field in ('equipment', 'judge_zone', 'skills'):
        unknowns.append(f'players.{field}')
    state=(frame.get('state_sync') or {}).get('observable_state') or {}
    timing={field:state.get(field) for field in ('round','current_turn_player','current_phase',
                                               'current_window','response_actor','visible_event_hint','requested_cards')}
    return {
        'schema': SCREEN_VIEW_SCHEMA,
        'timing': timing,
        'world_model': frame.get('world_model'),
        'observed_at': frame.get('observed_at'),
        'source_sha256': frame.get('source_sha256'),
        'stage': frame.get('stage'),
        'stage_zh': frame.get('stage_zh'),
        'prompt': frame.get('prompt', ''),
        'draft': frame.get('draft'),
        'public_cards': frame.get('public_cards') or [],
        'discard_count': frame.get('discard_count'),
        'discard_count_source': frame.get('discard_count_source'),
        'hand_complete': bool(frame.get('hand_complete')),
        'hand_count': len(hand),
        'hand': hand,
        'equipped_previews': frame.get('equipped_previews') or [],
        'conversion_observation': frame.get('conversion_observation'),
        'players': players,
        'controls': frame.get('controls') or [],
        'unknowns': unknowns,
    }


def build_action_plan(frame, plan):
    """Wrap one pilot intent; a multi-step action is executed across frames."""
    plan = plan or {}
    view = build_game_view(frame)
    if plan.get('kind') != 'CLICK':
        return {
            'schema': ACTION_PLAN_SCHEMA,
            'decision_id': f"{(frame.get('source_sha256') or '')[:16]}:WAIT",
            'created_at': _now(),
            'source': _source(frame),
            'algorithm': _algorithm(frame),
            'action': {
                'kind': 'WAIT',
                'step': 'WAIT',
                'reason_zh': plan.get('reason_zh', '当前没有可执行的点击建议'),
                'steps': [],
                'unknowns': view['unknowns'],
            },
            'situation': _situation(view),
        }
    step = plan.get('step', 'SELECT_CARD')
    total = plan.get('total_steps')
    index = STEP_ORDER.get(step)
    action = {
        'kind': plan.get('action_kind', 'USE_CARD'),
        'action_id': plan.get('action_id'),
        'step': step,
        'step_index': index,
        'total_steps': total,
        'remaining_steps': (total - index + 1) if isinstance(total, int) and index else None,
        'card': plan.get('card'),
        'target': plan.get('target'),
        'slot': plan.get('slot'),
        'template_id': plan.get('template_id'),
        'score': plan.get('score'),
        'rule_ref': plan.get('rule_ref'),
        'reason_zh': plan.get('reason_zh', ''),
        'steps': [{
            'kind': 'CLICK',
            'object_id': plan.get('object_id'),
            'point': list(plan.get('point') or []),
            'expect': plan.get('expect', 'UNKNOWN'),
        }],
        'unknowns': view['unknowns'],
        'legality_authority': plan.get('legality_authority', 'VISIBLE_CLIENT_INTERFACE'),
    }
    return {
        'schema': ACTION_PLAN_SCHEMA,
        'decision_id': f"{(frame.get('source_sha256') or '')[:16]}:{action['action_id']}",
        'created_at': _now(),
        'source': _source(frame),
        'algorithm': _algorithm(frame),
        'situation': _situation(view),
        'action': action,
        'candidates': list(frame.get('plan_candidates') or []),
    }


def _algorithm(frame):
    if frame.get('stage') == 'SELECT_GENERAL':
        return {'name': 'V2_DRAFT_SCORE', 'version': '1.0',
                'basis': '本地武将规则、可识别候选及自身座次',
                'optimality': 'APPROXIMATE_NOT_GLOBAL_OPTIMUM',
                'model_api_calls': 0}
    if frame.get('world_model') is not None:
        return {'name':'GAME_WORLD','version':'1.0','basis':frame.get('algorithm'),
                'model_api_calls':0}
    return {
        'name': 'GREEDY_SCREEN_PILOT',
        'version': '1.0',
        'basis': frame.get('algorithm') or 'UiPilot: 决策引擎.play_policy 权重 + 世界模型.card_models 牌规则',
        'optimality': 'APPROXIMATE_NOT_GLOBAL_OPTIMUM',
        'model_api_calls': 0,
    }


def _source(frame):
    return {
        'observed_at': frame.get('observed_at'),
        'source_sha256': frame.get('source_sha256'),
        'frame_number': frame.get('number'),
        'window_size': [431, 788],
    }


def _situation(view):
    return {
        'stage': view['stage'],
        'stage_zh': view['stage_zh'],
        'prompt': view['prompt'],
        'timing': view.get('timing'),
        'hand_count': view['hand_count'],
        'hand_complete': view['hand_complete'],
        'self_hp': next((p['hp'] for p in view['players'] if p['player_id'] == 'P3'), None),
        'players': [{'player_id': p['player_id'], 'hp': p['hp'],
                     'relationship': p['relationship']} for p in view['players']],
        'unknowns': view['unknowns'],
    }
