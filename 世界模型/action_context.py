"""Rule facts derived solely from a player's observation, never strategy scores."""
from copy import deepcopy


def skill_model(observation, skill_id):
    for model in observation.get('character_models', {}).values():
        for skill in model['skills']:
            if skill['skill_id'] == skill_id:
                return skill
    return None


def target_fact(observation, pid):
    player = observation.get('players', {}).get(pid)
    if player is None:
        return {'player_id': pid, 'known': False}
    viewer = observation['viewer']
    own_team = observation['players'][viewer]['team']
    return {'player_id': pid, 'seat': player['seat'], 'team_id': player['team'],
            'relation': 'SELF' if pid == viewer else 'TEAMMATE' if player['team'] == own_team else 'ENEMY',
            'hp': player['hp'], 'hand_count':player.get('hand_count'), 'alive': player['alive'], 'chained': player['chained'],
            'equipment': [c.get('effective', c)['name'] for c in player['equipment']]}


def action_facts(observation, action):
    params = action['parameters']
    answer = params.get('answer')
    fields = answer if isinstance(answer, dict) else params
    targets = fields.get('targets', [])
    targets = list(targets) if isinstance(targets, list) else []
    target = fields.get('target', params.get('rescue_target'))
    if isinstance(target, list):
        targets.extend(target)
    elif target is not None:
        targets.append(target)
    window = observation.get('decision_window', {})
    sid = params.get('skill', window.get('skill'))
    skill = skill_model(observation, sid)
    facts = {'targets': [target_fact(observation, pid) for pid in dict.fromkeys(targets)],
             'skill_id': sid, 'selected_name': fields.get('name')}
    # Only visible zones are indexed. Hidden-hand references remain opaque.
    visible = {}
    for player in observation.get('players', {}).values():
        for zone in ('hand', 'equipment', 'judge'):
            for card in player.get(zone, []):
                visible[card['uid']] = {'zone': zone, 'owner': player['player_id'],
                                       'card': deepcopy(card.get('effective', card))}
    materials = fields.get('cards', fields.get('uids', []))
    materials = list(materials) if isinstance(materials, list) else []
    uid = fields.get('uid', fields.get('card'))
    if uid is not None:
        materials.append(uid)
    facts['selected_cards'] = [visible[c] if isinstance(c, str) and c in visible
                               else {'reference': deepcopy(c), 'attributes': 'UNKNOWN'} for c in materials]
    if skill:
        facts['skill_name'] = skill['name']
        ir = skill.get('executable_ir', {})
        if ir.get('field_virtual') and isinstance(params.get('reward'),dict):
            facts['selected_name']=params['reward']['name']
            facts['targets']=[target_fact(observation,pid) for pid in params['reward'].get('targets',[])]
        conversion = ir.get('conversion')
        if conversion:
            cards = facts['selected_cards']
            name = cards[0].get('card', {}).get('name') if cards else None
            facts['selected_name'] = conversion.get('name_map', {}).get(name) if conversion.get('name_map') else conversion['outputs'][0]
            if conversion.get('history'):facts['selected_name']=params.get('name')
            facts['virtual_attribute_policy'] = deepcopy(conversion['attribute_policy'])
        if window and action['operation'] == '_answer_choice':
            from .skill_branches import resolve
            matching = [resolve(ir,b['ir_path']) for b in skill.get('event_branches',[])
                        if b['activation_type'] in ('TRIGGERED_OPTIONAL','TRIGGERED_MANDATORY')
                        and b['timing']['event']==window['stage']]
            facts['timing'] = window['stage']
            if matching:
                # State only card-selection cost, not a guessed total cost.
                facts['card_selection_costs'] = [deepcopy(h.get('choice_cards')) for h in matching]
                facts['requires_card_selection'] = any(h.get('choice_cards') for h in matching)
    if not facts['selected_name'] and action['operation'] in ('use_card', 'respond', 'rescue', 'use_followup_slash'):
        cards = facts['selected_cards']
        if cards:
            facts['selected_name'] = cards[0].get('card', {}).get('name')
    facts['card_rule_references'] = list(dict.fromkeys(
        ([facts['selected_name']] if facts['selected_name'] else []) +
        [name for t in facts['targets'] for name in t.get('equipment', [])]))
    if facts['selected_name']:
        from .card_models import rule_for
        try: rule=rule_for(facts['selected_name'])
        except KeyError: rule=None
        if rule:
            facts['card_rule_ref']=rule['id']
            roles=rule['target']['roles']
            facts['target_roles']=[{'player_id':pid,'role':roles[i] if i<len(roles) else roles[-1]}
                                   for i,pid in enumerate(targets) if roles]
    facts['living_chained_players'] = [pid for pid, p in observation.get('players', {}).items() if p['alive'] and p['chained']]
    facts['effect_status'] = 'NOT_RESOLVED'
    return facts
