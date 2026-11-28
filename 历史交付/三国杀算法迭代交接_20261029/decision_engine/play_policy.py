"""Observation-only tactical estimates. This module never grants legal actions.

Scores are explicit heuristic points, not probabilities or runtime predictions.
Every candidate is retained; unsupported effects remain visible in the audit.
"""
from copy import deepcopy

from world_model.action_context import action_facts, skill_model
from world_model.card_models import rule_for


WEIGHTS = {'card': 1, 'draw': 2, 'hp': 4, 'dying_exposure': 6,
           'keep_dodge': 1, 'keep_rescue': 2, 'equip_empty_slot': 1}
SLASH = {'杀', '火杀', '雷杀'}


def _name(card):
    return card.get('effective', card).get('name')


def evaluate_play(observation, actions):
    """Evaluate a complete PLAY action list using only a projected observation."""
    actor = observation['viewer']
    own = observation['players'][actor]
    if not actions or any(a['actor'] != actor or a['revision'] != observation['revision'] for a in actions):
        raise ValueError('empty_or_stale_candidates')
    rows = []
    for action in actions:
        facts = action_facts(observation, action)
        row = {'action_id': action['action_id'], 'type': action['type'],
               'facts': facts, 'terms': [], 'unknowns': [], 'status': 'ASSESSED',
               'rule_ref': None, 'timing': {'event': 'PHASE_ACTIVE_WINDOW', 'phase': 'PLAY'}}

        def add(kind, value, **details):
            row['terms'].append({'kind': kind, 'points': value, **details})

        def relation(pid):
            return 1 if observation['players'][pid]['team'] == own['team'] else -1

        def hp_value(pid, amount):
            p = observation['players'][pid]
            # Damage is conditional; reaching dying is never labelled a confirmed kill.
            return amount * WEIGHTS['hp'] + (WEIGHTS['dying_exposure'] if p['hp'] <= amount else 0)

        materials = facts['selected_cards']
        name = facts['selected_name']
        targets = [t['player_id'] for t in facts['targets']]
        if action['type'] == 'END_PLAY_PHASE':
            excess = max(0, own['hand_count'] - own['rules']['hand_limit'])
            add('DISCARD_EXCESS', -excess, cards=excess)
        elif action['type'] in {'USE_CARD', 'USE_SKILL_CARD', 'USE_WEAPON_CARD'}:
            if action['type'] == 'USE_WEAPON_CARD':
                name = '杀'
                facts['selected_name'] = name
            try:
                rule = rule_for(name)
            except KeyError:
                rule = None
            if rule is None:
                row['status'] = 'UNASSESSED'
                row['unknowns'].append('MISSING_CARD_CONTRACT')
            else:
                row['rule_ref'] = rule['id']
                effects = rule['effects']
                ops = {e['op'] for e in effects}
                if 'EQUIP' in ops:
                    category = rule['category']
                    old = [c for c in own['equipment'] if c['category'] == category]
                    if not old:
                        add('EQUIP_EMPTY_SLOT', WEIGHTS['equip_empty_slot'])
                    else:
                        row['unknowns'].append('EQUIPMENT_REPLACEMENT_TRADEOFF')
                    # Moving a hand card into equipment does not destroy a team resource.
                else:
                    add('MATERIAL_COST', -len(materials) * WEIGHTS['card'])
                if name in SLASH:
                    if len(targets) > 1:
                        row['status'] = 'UNASSESSED'
                        row['unknowns'].append('MULTI_TARGET_SEQUENTIAL_STATE_CHANGES')
                    nature = next(e['nature'] for e in effects if e['op'] == 'DAMAGE')
                    if action['parameters'].get('weapon_options', {}).get('fan'):
                        nature = 'FIRE'
                    weapons = {_name(c) for c in own['equipment']}
                    for pid in targets:
                        p = observation['players'][pid]
                        armor = {_name(c) for c in p['equipment']}
                        ignore = '青釭剑' in weapons
                        color = materials[0].get('card', {}).get('color') if len(materials) == 1 else None
                        if len(materials) == 1 and color is None:
                            suit = materials[0].get('card', {}).get('suit')
                            color = 'black' if suit in ('spade', 'club') else 'red' if suit in ('heart', 'diamond') else None
                        if len(materials) > 1:
                            colors = {m.get('card', {}).get('color') for m in materials}
                            color = next(iter(colors)) if len(colors) == 1 else None
                        blocked = not ignore and (('藤甲' in armor and nature == 'NORMAL') or
                                  ('仁王盾' in armor and color == 'black'))
                        if blocked:
                            add('PUBLIC_ARMOR_PREVENTION', 0, target=pid)
                            continue
                        amount = 1 + own.get('wine_bonus', 0)
                        if '古锭刀' in weapons and p['hand_count'] == 0:
                            amount += 1
                        victims = [pid]
                        if nature in ('FIRE', 'THUNDER') and p['chained']:
                            victims += [v for v, other in observation['players'].items()
                                        if other['alive'] and other['chained'] and v != pid]
                        # A chain is one propagation, not a fresh attack on each member.
                        propagated = amount
                        if not ignore and nature == 'FIRE' and '藤甲' in armor:
                            propagated += 1
                        if not ignore and '白银狮子' in armor:
                            propagated = min(propagated, 1)
                        total = 0
                        for victim in victims:
                            v = observation['players'][victim]
                            damage = propagated
                            if victim != pid:
                                equips = {_name(c) for c in v['equipment']}
                                if nature == 'FIRE' and '藤甲' in equips:
                                    damage += 1
                                if '白银狮子' in equips:
                                    damage = min(damage, 1)
                            total -= relation(victim) * hp_value(victim, damage)
                        add('CONDITIONAL_HIT_TEAM_HP', total, target=pid, victims=victims,
                            condition='RESPONSE_FAILED_AND_NO_OTHER_MODIFIERS')
                        row['unknowns'].extend(['RESPONSE_OUTCOME', 'SKILL_DAMAGE_AND_COUNTERATTACK'])
                elif ops == {'DRAW'}:
                    add('CONDITIONAL_DRAW', sum(e['count'] for e in effects) * WEIGHTS['draw'])
                    row['unknowns'].append('NULLIFICATION_AND_DRAW_IDENTITIES')
                elif ops == {'RECOVER'}:
                    recipients = targets
                    if rule['target'].get('population') == 'ALL_LIVING':
                        recipients = [p for p, data in observation['players'].items() if data['alive']]
                    amount = next(e['amount'] for e in effects)
                    value = sum(relation(p) * min(amount, observation['players'][p]['max_hp'] -
                                observation['players'][p]['hp']) * WEIGHTS['hp'] for p in recipients)
                    add('RECOVERY_TEAM_NET', value)
                    if rule.get('nullification'):
                        row['unknowns'].append('NULLIFICATION')
                elif ops == {'TOGGLE_CHAIN', 'RECAST_DRAW'} and not targets:
                    add('RECAST_DRAW', WEIGHTS['draw'])
                    row['unknowns'].append('DRAW_IDENTITIES')
                elif 'EQUIP' not in ops:
                    row['status'] = 'UNASSESSED'
                    row['unknowns'].append('UNSUPPORTED_EFFECT_COMPARISON')
        elif action['type'] == 'ACTIVATE_SKILL':
            model = skill_model(observation, action['parameters']['skill'])
            ir = (model or {}).get('executable_ir', {})
            row['rule_ref'] = action['parameters']['skill']
            supported = {'DRAW', 'LOSE_HP', 'RECOVER', 'TRANSFER_SELECTED'}
            effects = ir.get('effects', [])
            if not effects or any(e['op'] not in supported for e in effects) or any(
                    e['op'] != 'DISCARD_SELECTED' for e in ir.get('costs', [])):
                row['status'] = 'UNASSESSED'
                row['unknowns'].append('UNSUPPORTED_SKILL_EFFECT')
            else:
                if ir.get('costs'):
                    add('SKILL_MATERIAL_COST', -len(materials) * WEIGHTS['card'])
                for effect in effects:
                    ref = effect.get('player', effect.get('target', {'ref': 'owner'}))
                    if ref == {'ref': 'owner'}:
                        pid = actor
                    elif ref == {'ref': 'args.target'} and len(targets) == 1:
                        pid = targets[0]
                    else:
                        row['status'] = 'UNASSESSED'
                        row['unknowns'].append('UNSUPPORTED_SKILL_TARGET')
                        continue
                    op = effect['op']
                    if op == 'DRAW':
                        count = effect['count']
                        replacement = isinstance(count, dict) and count.get('op') == 'SELECTED_COUNT'
                        if replacement:
                            count = len(materials)
                        if not isinstance(count, int):
                            row['status'] = 'UNASSESSED'
                            row['unknowns'].append('UNSUPPORTED_DRAW_COUNT')
                            continue
                        # An exchange is card neutral, not free production of new resources.
                        add('SKILL_DRAW', relation(pid) * count * (WEIGHTS['card'] if replacement else WEIGHTS['draw']))
                        row['unknowns'].append('DRAW_IDENTITIES')
                    elif op == 'LOSE_HP':
                        add('SKILL_HP_COST', -relation(pid) * hp_value(pid, effect['amount']))
                    elif op == 'RECOVER':
                        p = observation['players'][pid]
                        add('SKILL_RECOVER', relation(pid) * min(effect['amount'], p['max_hp'] - p['hp']) * WEIGHTS['hp'])
                    elif op == 'TRANSFER_SELECTED':
                        add('TRANSFER_TEAM_NET', (relation(pid) - 1) * len(materials))
                if ir.get('listeners'):
                    row['unknowns'].append('SKILL_LISTENER_FOLLOWUP')
        else:
            row['status'] = 'UNASSESSED'
            row['unknowns'].append('SKILL_OR_INTERACTION_REQUIRES_REVIEW')

        # Do not silently spend the last defense or rescue material on an attack.
        if name in SLASH or action['type'] == 'ACTIVATE_SKILL' and materials:
            used = [m.get('card', {}).get('name') for m in materials]
            remaining = [c for c in own.get('hand', []) if c['uid'] not in
                         action['parameters'].get('cards', []) and c['uid'] != action['parameters'].get('uid')]
            if '闪' in used and not any(_name(c) == '闪' for c in remaining):
                add('LAST_DODGE_OPPORTUNITY_COST', -WEIGHTS['keep_dodge'])
            rescue_count = sum(n in ('桃', '酒') for n in used)
            if rescue_count:
                add('RESCUE_MATERIAL_OPPORTUNITY_COST', -rescue_count * WEIGHTS['keep_rescue'])
        row['score'] = sum(t['points'] for t in row['terms']) if row['status'] == 'ASSESSED' else None
        row['unknowns'] = sorted(set(row['unknowns']))
        rows.append(row)
    from .play_tactics import extend_evaluation
    extend_evaluation(observation, actions, rows, WEIGHTS)
    from .active_skill_priors import extend_active_priors
    extend_active_priors(observation,actions,rows,WEIGHTS)
    # Bounded conditional route: wine now, one currently legal Slash after it.
    # Recompute from a fresh observation after wine; never execute the old action ID.
    slash_rows = [r for r in rows if r['score'] is not None and r['score'] > 0 and
                  r['facts']['selected_name'] in SLASH and len(r['facts']['targets']) == 1 and
                  any(t['kind'] == 'SEQUENTIAL_SLASH_TEAM_NET' and t.get('damage') for t in r['terms']) and
                  not observation['players'][r['facts']['targets'][0]['player_id']]['chained']]
    for row in rows:
        if row['facts']['selected_name'] != '酒' or not slash_rows or own.get('wine_bonus', 0):
            continue
        routes = []
        for slash in slash_rows:
            target = slash['facts']['targets'][0]
            if target['team_id'] == own['team'] or '白银狮子' in target['equipment']:
                continue
            # Materials for wine and the follow-up must be disjoint.
            wine_action = next(a for a in actions if a['action_id'] == row['action_id'])
            followup = next(a for a in actions if a['action_id'] == slash['action_id'])
            paid = set(wine_action['parameters'].get('cards', [])) | {wine_action['parameters'].get('uid')}
            next_paid = set(followup['parameters'].get('cards', [])) | {followup['parameters'].get('uid')}
            if (paid & next_paid) - {None}:
                continue
            extra = WEIGHTS['hp']
            baseline = 1 + int(any(_name(c) == '古锭刀' for c in own['equipment']) and target['hand_count'] == 0)
            if '藤甲' in target['equipment'] and slash['facts']['selected_name'] == '火杀':
                baseline += 1
            if target['hp'] == baseline + 1:
                extra += WEIGHTS['dying_exposure']
            routes.append((slash['score'] + extra, slash['action_id']))
        if routes:
            value, followup_id = max(routes)
            row['status'] = 'ASSESSED'
            row['unknowns'] = ['FOLLOWUP_MUST_REPLAN', 'RESPONSE_OUTCOME', 'SKILL_DAMAGE_AND_COUNTERATTACK']
            row['terms'].append({'kind': 'CONDITIONAL_WINE_SLASH_ROUTE', 'points': value,
                                 'followup_action_reference': followup_id, 'executable_sequence': False})
            row['score'] = sum(t['points'] for t in row['terms'])
    from .play_projection import annotate_coverage
    complete_skills = annotate_coverage(rows)
    return {'schema_version': 'play-value/1.1', 'revision': observation['revision'],
            'weights': dict(WEIGHTS), 'score_kind': 'HEURISTIC_NOT_WIN_PROBABILITY',
            'candidates': rows, 'complete_comparison': all(r['status'] == 'ASSESSED' for r in rows),
            'complete_skill_chain_projection': complete_skills,
            'guaranteed_profit': False}


def choose_play(observation, actions):
    """Choose one current legal action, returning a complete reviewable value packet.

    Unsupported candidates are retained for another policy to review. The caller
    must not describe this bounded chooser as an optimal full-game policy.
    """
    if observation.get('phase', {}).get('phase') != 'PLAY' or observation.get('decision_window') or observation.get('response_windows') or observation.get('dying'):
        raise ValueError('not_an_active_play_window')
    evaluation = evaluate_play(observation, actions)
    assessed = [r for r in evaluation['candidates'] if r['score'] is not None]
    if not assessed:
        raise ValueError('no_assessed_play_action')
    # Stable tie break; hold resources on zero-value ties rather than cycling equipment.
    selected = max(assessed, key=lambda r: (r['score'], r['type'] == 'END_PLAY_PHASE', -len(r['unknowns']), r['action_id']))
    evaluation['chosen_action_id'] = selected['action_id']
    return deepcopy(next(a for a in actions if a['action_id'] == selected['action_id'])), evaluation


def choose_action(observation, actions):
    """Replan at every canonical play/response/skill choice window."""
    if (observation.get('phase', {}).get('phase') == 'PLAY' and not observation.get('decision_window')
            and not observation.get('response_windows') and not observation.get('dying')
            and any(a['type'] == 'END_PLAY_PHASE' for a in actions)):
        return choose_play(observation, actions)
    from .play_interactions import choose_effect
    return choose_effect(observation, actions, WEIGHTS)
