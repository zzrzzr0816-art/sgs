"""Experimental visible-only Tianqi/Duel preview, not a general skill executor.

Consumes typed public facts and externally checked candidates. No benchmark labels,
scalar utility, hidden identities, or probabilities are used to produce branches.
"""
from copy import deepcopy

SHA_NAMES = {'杀', '火杀', '雷杀'}


def _exact(player):
    return len(player['known_hand']) == player['hand_count']


def _damage_branch(state, receiver, damage, condition):
    p = state['players'][receiver]
    after = p['hp'] - damage
    rescue_names = {'桃', '酒'} if receiver == state['actor'] else {'桃'}
    rescue_uncertain = any(not _exact(q) for q in state['players'].values())
    rescue_visible = any('桃' in q['known_hand'] for q in state['players'].values())
    rescue_visible |= any(n in rescue_names for n in p['known_hand'])
    # Recovery timing for Tianqi cards is not client-verified; never assume these
    # cards cannot rescue at the next damage/dying boundary.
    rescue_uncertain |= any('桃' in q.get('sealed', []) for q in state['players'].values())
    return {'condition': condition, 'damage_target': receiver, 'damage': damage,
            'hp_after': after, 'enters_dying': after <= 0,
            'death_without_rescue': after <= 0 and not rescue_visible and not rescue_uncertain,
            'rescue_visible': rescue_visible, 'rescue_uncertain': rescue_uncertain,
            'damage_kind': 'normal', 'chain_propagates': False}


def duel_preview(state, target):
    """Follow the maximum available ordinary Sha response, keeping unknowns explicit."""
    state = deepcopy(state)
    actor = state['actor']
    own = state['players'][actor]
    if '决斗' not in own['known_hand'] or target not in state.get('duel_legal_targets', []):
        return {'supported': False, 'reason': 'no_current_legal_duel'}
    own['known_hand'].remove('决斗')
    own['hand_count'] -= 1
    target_p = state['players'][target]
    if not _exact(own) or not _exact(target_p):
        return {'supported': True, 'first_responder': target,
                'reasonable_reply': 'UNKNOWN', 'unknown': 'Unknown cards may provide Sha or rescue; no hit probability inferred.',
                'branches': [_damage_branch(state, target, 1 + target_p.get('damage_bonus', 0), 'Target cannot or does not respond with Sha'),
                             _damage_branch(state, actor, 1 + own.get('damage_bonus', 0), 'Target responds with Sha and actor cannot respond')],
                'mechanism': 'Normal Duel damage does not propagate through chained players.'}
    branches = [_damage_branch(state, target, 1 + target_p.get('damage_bonus', 0), 'Target declines the first response')]
    responder, other = target, actor
    while True:
        p = state['players'][responder]
        sha = next((n for n in p['known_hand'] if n in SHA_NAMES), None)
        if sha is None:
            reply = _damage_branch(state, responder, 1 + p.get('damage_bonus', 0), 'Both respond with available Sha until the first unable responder')
            break
        p['known_hand'].remove(sha)
        p['hand_count'] -= 1
        responder, other = other, responder
    branches.append(reply)
    return {'supported': True, 'first_responder': target, 'reasonable_reply': reply,
            'branches': branches, 'mechanism': 'Target responds first; whoever cannot respond takes damage from the other player. Damage bonus belongs to the receiver and expires this turn. Normal damage never chains.'}


def preview_actions(state, candidates):
    if not state.get('other_skills_disabled') or state.get('equipment_present'):
        raise ValueError('preview_requires_explicit_no_other_modifiers')
    if state.get('phase') != 'play':
        raise ValueError('unsupported_preview_phase')
    for p in state['players'].values():
        if p['hand_count'] < len(p['known_hand']) or p['hand_count'] < 0:
            raise ValueError('invalid_public_hand')
    rows = []
    for action in candidates:
        row = {'candidate_id': action['candidate_id'], 'type': action['type'], 'target': action.get('target')}
        if action['type'] == 'duel':
            row['duel'] = duel_preview(state, action['target'])
        elif action['type'] == 'tianqi':
            if state['tianqi_used']:
                raise ValueError('tianqi_already_used')
            after = deepcopy(state)
            p = after['players'][action['target']]
            if not _exact(p):
                row['unknown'] = 'Unknown hand identities prevent exact seal/refill expansion.'
                rows.append(row)
                continue
            used = set(state['used_names'])
            removed = [n for n in p['known_hand'] if n in used]
            remaining = [n for n in p['known_hand'] if n not in used]
            all_placed = bool(removed) and len(removed) == p['hand_count']
            refill_allowed = all_placed or bool(set(removed) & set(state['recorded_names']))
            if action.get('refill') and not refill_allowed:
                raise ValueError('tianqi_refill_condition_unmet')
            p['known_hand'], p['hand_count'] = remaining, len(remaining)
            p.setdefault('sealed', []).extend(removed)
            drawn = max(0, p['max_hp'] - p['hand_count']) if action.get('refill') else 0
            p['hand_count'] += drawn  # Draw identities stay unknown.
            after['tianqi_used'] = True
            row['immediate'] = {'placed_cards': removed, 'remaining_known_hand': remaining,
                'hand_count_after': p['hand_count'], 'drawn_unknown_cards': drawn,
                'refill_allowed': refill_allowed, 'refill_is_optional': True,
                'beneficiary': action['target'], 'beneficiary_relation': 'ally' if action['target'] in state['team'] else 'enemy',
                'sealed_cards_can_respond_as_hand': False, 'tianqi_used_after': True}
            row['followup_duel'] = duel_preview(after, action['target'])
            row['after_state'] = after
        elif action['type'] == 'end_play':
            row['immediate'] = {'new_damage': 0, 'damage_bonus_after_turn_end': 0,
                                'unknown_next_turn': True}
        else:
            row['unknown'] = 'Unsupported candidate type'
        rows.append(row)
    return {'candidate_outcomes': rows,
            'scope': 'Experimental local rule preview: only public/exact hands, no other skills/equipment, Tianqi followed by one ordinary Duel. Legal candidates are supplied externally; this is not a complete Zhi executor.',
            'mechanism_checks': {'duel_first_responder': 'target', 'duel_damage_is_elemental': False,
                'sealed_cards_can_respond': False, 'zhongxin_bonus_survives_turn_end': False},
            'unverified': 'Tianqi next-damage return timing; sealed recovery cards make rescue uncertain. Unknown draws are not guaranteed Sha, Peach, or damage.'}
