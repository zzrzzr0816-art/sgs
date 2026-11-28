"""Evaluate canonical effect/skill choices without reading private world state."""
from copy import deepcopy

from 世界模型.action_context import action_facts, skill_model
from 世界模型.card_models import rule_for
from .play_tactics import Tactics, SLASH
from .play_projection import SkillProjection


def current_use(observation, action):
    use_id = action['parameters'].get('use_id')
    window_id = action['parameters'].get('window_id')
    if window_id:
        window = next((w for w in observation.get('response_windows', []) if w['window_id'] == window_id), {})
        use_id = window.get('source_event')
    return next((e for e in reversed(observation.get('public_history', [])) if e['event_id'] == use_id), observation.get('current_event') or {})


def evaluate_interactions(observation, actions, weights):
    ctx = Tactics(observation, actions, weights)
    rows = []
    window = observation.get('decision_window', {})
    event = observation.get('current_event') or {}
    for action in actions:
        facts = action_facts(observation, action)
        row = {'action_id': action['action_id'], 'type': action['type'], 'facts': facts,
               'terms': [], 'unknowns': [], 'branches': [], 'skill_chain': [], 'status': 'ASSESSED',
               'rule_ref': window.get('skill'),
               'timing': {'event': window.get('stage') or event.get('stage') or 'RESPONSE_WINDOW_OPEN',
                          'event_id': window.get('event_id') or event.get('event_id')}}

        def add(kind, points, **details):
            row['terms'].append({'kind': kind, 'points': points, **details})

        from .support_priors import interaction as support_interaction
        if support_interaction(ctx,row,action,window,event):
            row['score']=sum(t['points'] for t in row['terms']);rows.append(row);continue
        params = action['parameters']; answer = params.get('answer')
        kind = action['type']; use = current_use(observation, action); data = use.get('data', {})
        name = data.get('name') or data.get('card_view', {}).get('name')
        if kind == 'SELECT_CARD':
            selected = params['uid']
            if isinstance(selected, dict) and 'hidden_hand' in selected:
                material = {'owner': selected['hidden_hand']['owner'], 'zone': 'hand', 'card': {'name': 'UNKNOWN'}, 'uid': None}
            else:
                material = ctx.cards.get(selected)
            if material is None or not name:
                row['status'] = 'UNASSESSED'; row['unknowns'].append('SELECTION_CONTEXT_MISSING')
            elif name == '五谷丰登':
                n = material['card']['name']
                premium = 1 if n == '桃' and ctx.own['hp'] < ctx.own['max_hp'] else 0
                add('HARVEST_VISIBLE_CARD', 1 + premium)
            else:
                points, routes, unknowns = ctx.removal(material, name == '顺手牵羊')
                add('SELECTED_REMOVAL', points, followup_routes=routes)
                row['unknowns'].extend(unknowns)
        elif kind == 'PAY_COST':
            target = data.get('current_target') or (data.get('targets') or [use.get('target')])[0]
            if target in observation['players']:
                points, damage, unknowns = ctx.damage(ctx.actor, target, 'FIRE')
                add('FIRE_ATTACK_PAYMENT', points - len(facts['selected_cards']) - ctx.reserve_cost(action), damage=damage)
                row['unknowns'].extend(unknowns + ['DAMAGE_SKILL_RESPONSES'])
            else:
                row['status'] = 'UNASSESSED'; row['unknowns'].append('FIRE_TARGET_MISSING')
        elif kind == 'REVEAL_CARD':
            # Reveal changes information, not ownership; hidden opponent matching stays unknown.
            add('REVEAL_WITHOUT_TRANSFER', 0)
            row['unknowns'].append('OPPONENT_MATCHING_SUIT')
        elif kind in ('RESCUE', 'USE_SKILL_CARD') and observation.get('dying'):
            target = params.get('target') or params.get('rescue_target') or (params.get('player') if action['operation']=='rescue_skill' else None)
            if target in observation['players']:
                add('RESCUE_TEAM_SURVIVAL', ctx.relation(target) * (weights['hp'] + weights['dying_exposure']) - len(facts['selected_cards']))
                row['unknowns'].append('ADDITIONAL_RESCUE_MAY_BE_REQUIRED')
            else:
                row['status'] = 'UNASSESSED'
        elif kind == 'CHOOSE' and window.get('kind') == 'commit_reveal_card':
            from 世界模型.active_mechanisms import EQUIPMENT_CATEGORIES
            def category(c):
                raw=c.get('effective',c)['category']
                return '装备牌' if raw in EQUIPMENT_CATEGORIES else raw
            chosen=ctx.cards.get(answer)
            if chosen is None:row['status']='UNASSESSED'
            else:
                count=sum(category(c)==category(chosen['card']) for c in ctx.own.get('hand',[]))
                direction=1 if window.get('skill_owner')==ctx.actor else -1
                add('OWN_CATEGORY_COMMIT_WITHOUT_OPPONENT_PEEK',direction*count*.1)
                row['unknowns'].append('OTHER_CARD_STAYS_HIDDEN_UNTIL_BOTH_COMMIT')
        elif kind=='CHOOSE' and window.get('kind') in ('revealed_hand_control','select_skill_card','optional_resource_damage'):
            from .advanced_decisions import interaction
            if not interaction(ctx,action,row,window,event):row['status']='UNASSESSED'
        elif kind=='CHOOSE' and window.get('kind')=='transfer_hand_card':
            from .resource_rhythm_priors import transfer_score
            points=transfer_score(ctx,answer,window,event)
            if points is None:row['status']='UNASSESSED'
            else:add('DONOR_MATERIAL_AND_RECIPIENT_NEED',points)
        elif kind=='CHOOSE' and window.get('kind')=='give_revealed_or_slash':
            owner=window['skill_owner']
            points=-1+ctx.relation(owner) if answer=='GIVE' else ctx.damage(owner,ctx.actor,'NORMAL',1+observation['players'][owner].get('wine_bonus',0),True)[0]
            add('REVEALED_GIFT_VERSUS_ACTUAL_SLASH_RISK',points)
        elif kind=='CHOOSE' and window.get('kind')=='equipment_or_disable':
            if answer=='DISCARD_EQUIPMENT':points=sum(ctx.removal(m,False)[0] for m in ctx.removable(ctx.actor) if m['zone']=='equipment')
            else:
                owner=window['skill_owner'];color=event.get('data',{}).get('card_view',{}).get('color')
                points=ctx.damage(owner,ctx.actor,'NORMAL',1+observation['players'][owner].get('wine_bonus',0),True,color)[0]
                points-=.5*len(ctx.own.get('skills',[]))
            add('TARGET_ALL_EQUIPMENT_VERSUS_SUPPRESSION_AND_DAMAGE',points)
        elif kind == 'CHOOSE' and window.get('kind') == 'virtual_basic_card':
            name = answer['name']; targets = answer.get('targets', [])
            if name in SLASH:
                nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(name, 'NORMAL')
                points, damage, unknowns = ctx.damage(ctx.actor, targets[0], nature, 1 + ctx.own.get('wine_bonus', 0), True)
                add('VIRTUAL_ATTACK', points, damage=damage)
                row['unknowns'].extend(unknowns + ['RESPONSE_AND_RESCUE'])
            elif name == '桃':
                add('VIRTUAL_RECOVER', min(1, ctx.own['max_hp'] - ctx.own['hp']) * weights['hp'])
            elif name == '酒':
                add('VIRTUAL_WINE_PENDING_ATTACK', 0)
                row['unknowns'].append('FUTURE_SLASH_LEGALITY')
        elif kind == 'CHOOSE' and window.get('kind') == 'allocate_viewed_cards':
            add('ALLOCATE_TEAM_CARDS', sum(ctx.relation(pid) for pid in answer))
        elif kind == 'CHOOSE' and window.get('kind') == 'discard_two_or_take_damage':
            if answer == 'damage':
                rescue = ctx.self_rescue_cost(1)
                if rescue:
                    cost, count = rescue
                    add('COUNTER_DAMAGE_THEN_KNOWN_SELF_RESCUE', -cost, rescue_cards_required=count)
                    row['unknowns'].append('SELF_RESCUE_REVALIDATE_AT_DYING_WINDOW')
                else:
                    add('TAKE_COUNTER_DAMAGE', -ctx.hp_value(ctx.actor, 1))
            else:
                add('DISCARD_TO_PREVENT_COUNTER_DAMAGE', -len(answer['cards']) - ctx.reserve_cost(action))
        elif kind == 'CHOOSE' and window.get('kind') == 'choose_suit':
            add('SUIT_GUESS_UNKNOWN_DISTRIBUTION', 0)
            row['unknowns'].append('OPPONENT_HAND_SUIT_DISTRIBUTION')
        elif kind == 'CHOOSE' and window.get('kind') == 'continue_judgment':
            add('CONDITIONAL_CONTINUATION', 1)
            row['unknowns'].append('NEXT_JUDGMENT_UNKNOWN')
        elif kind == 'CHOOSE' and window.get('kind') in ('discard_two_for_hit', 'prevent_damage_and_discard', 'discard_one_mount', 'discard_or_source_draw'):
            effect_kind = window['kind']
            current = observation.get('current_event') or {}
            effect_data = current.get('data', {})
            source = current.get('source')
            target = effect_data.get('current_target') or current.get('target') or (effect_data.get('targets') or [None])[0]
            if effect_kind == 'discard_two_for_hit' and target in observation['players']:
                nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(effect_data.get('name'), 'NORMAL')
                amount = 1 + effect_data.get('damage_bonus', 0)
                points, damage, _ = ctx.damage(source, target, nature, amount, True, effect_data.get('card_view', {}).get('color'))
                add('AXE_COST_THEN_FORCED_DAMAGE', points - len(facts['selected_cards']) - ctx.reserve_cost(action), damage=damage)
            elif effect_kind == 'prevent_damage_and_discard' and target in observation['players']:
                damage = -ctx.relation(target) * ctx.hp_value(target, effect_data.get('amount', 1))
                cards = [ctx.cards[c] for c in ctx.material_ids(action) if c in ctx.cards]
                discard = sum(ctx.removal(c, False)[0] for c in cards)
                add('ICE_SWORD_PREVENT_DAMAGE_AND_DISCARD', discard - damage)
            elif effect_kind == 'discard_one_mount':
                cards = [ctx.cards[c] for c in ctx.material_ids(action) if c in ctx.cards]
                add('BOW_REMOVE_SELECTED_MOUNT', sum(ctx.removal(c, False)[0] for c in cards))
            elif effect_kind == 'discard_or_source_draw':
                add('DUAL_SWORDS_DISCARD', -len(facts['selected_cards']) - ctx.reserve_cost(action))
            else:
                row['status'] = 'UNASSESSED'; row['unknowns'].append('EQUIPMENT_EVENT_CONTEXT_MISSING')
            projection = SkillProjection(observation, ctx.actor, weights)
            projection.move(facts['selected_cards'])
            row['terms'].extend(projection.terms); row['skill_chain'].extend(projection.trace); row['unknowns'].extend(projection.unknowns)
        elif kind == 'CHOOSE' and window.get('kind') == 'activate_or_pass':
            evaluate_skill_choice(ctx, row, action, observation, weights)
        elif kind == 'CHOOSE' and window.get('kind') == 'yinghun_mode':
            context = observation.get('choice_context') or {}
            target = context.get('target')
            lost = context.get('lost_hp')
            if target in observation['players'] and isinstance(lost, int) and lost > 0:
                draw, discard = (lost, 1) if answer == 1 else (1, lost)
                add('YINGHUN_MODE_TEAM_NET',
                    ctx.relation(target) * (draw * weights['draw'] - discard * weights['card']),
                    draw=draw, discard=discard)
            else:
                row['status'] = 'UNASSESSED'; row['unknowns'].append('YINGHUN_CONTEXT_MISSING')
        elif kind == 'CHOOSE' and window.get('kind') == 'yinghun_discard':
            cards = answer if isinstance(answer, list) else []
            add('YINGHUN_REQUIRED_DISCARD', -len(cards) * weights['card'])
        elif kind == 'CHOOSE' and window.get('kind') == 'discard_basic_or_nullify':
            if answer is False or answer is None:
                add('LET_THE_SLASH_BE_NULLIFIED', 0)
            else:
                target = event.get('target')
                points = -ctx.relation(target) * ctx.hp_value(target, 1) if target in observation['players'] else 0
                add('DISCARD_BASIC_TO_KEEP_THE_SLASH', points - weights['card'])
                row['unknowns'].append('SLASH_DAMAGE_SKILL_RESPONSES')
        elif kind == 'CHOOSE' and window.get('kind') == 'choose_discarded_hand_card':
            donor = event.get('source')
            if donor in observation['players']:
                # Either way the owner keeps the rest; only this one card moves to
                # the donor, so its sign follows the donor's side.
                add('GUZHENG_RETURN_TO_DONOR',
                    ctx.relation(donor) * weights['card'] if answer is not False else 0)
            else:
                row['status'] = 'UNASSESSED'; row['unknowns'].append('DONOR_CONTEXT_MISSING')
        elif kind == 'CHOOSE' and window.get('kind') == 'shuangxiong_pick':
            material = ctx.cards.get(answer)
            if material is None:
                row['status'] = 'UNASSESSED'; row['unknowns'].append('REVEALED_CARD_MISSING')
            else:
                card = material['card']
                premium = weights['hp'] if card.get('name') == '桃' else 0
                add('SHUANGXIONG_TAKE_BETTER_CARD', weights['card'] + premium, name=card.get('name'))
                row['unknowns'].append('OPPOSITE_COLOUR_HAND_COUNT')
        elif kind == 'CHOOSE' and window.get('kind') == 'optional_skill_target':
            context = observation.get('choice_context') or {}
            card_name = context.get('name')
            target = answer
            if target is None:
                add('DECLINE_OPTIONAL_VIRTUAL', 0)
            elif target in observation['players']:
                if card_name in ('杀', '火杀', '雷杀'):
                    add('OPTIONAL_VIRTUAL_SLASH',
                        ctx.damage(ctx.actor, target, 'NORMAL', 1, slash=True)[0],
                        name=card_name)
                else:
                    # 过河拆桥-style removal of one target card.
                    add('OPTIONAL_VIRTUAL_DISCARD',
                        -ctx.relation(target) * weights['card'], name=card_name)
            else:
                row['status'] = 'UNASSESSED'
                row['unknowns'].append('OPTIONAL_TARGET_CONTEXT_MISSING')
        elif kind == 'CHOOSE' and window.get('kind') == 'quhu_damage_target':
            target = answer
            if target in observation['players']:
                # The damage source is the contest opponent, so only the side of
                # the victim matters here.
                add('QUHU_DAMAGE_TEAM_NET', -ctx.relation(target) * ctx.hp_value(target, 1))
                row['unknowns'].append('DAMAGE_SKILL_RESPONSES')
            else:
                row['status'] = 'UNASSESSED'; row['unknowns'].append('QUHU_TARGET_MISSING')
        elif kind == 'PASS':
            if window.get('kind') == 'discard_or_source_draw' and event.get('source') in observation['players']:
                add('DUAL_SWORDS_ALLOW_SOURCE_DRAW', ctx.relation(event['source']) * weights['draw'])
            else:
                add('DECLINE', 0)
        elif kind in ('RESPOND', 'USE_SKILL_CARD', 'USE_WEAPON_CARD', 'USE_EQUIPMENT') and observation.get('response_windows'):
            requested = next((w['requested_response'] for w in observation['response_windows'] if w['window_id'] == params.get('window_id')), None)
            if requested == '无懈可击':
                effect, polarity = nullification_context(ctx, action)
                if effect is None:
                    row['status'] = 'UNASSESSED'; row['unknowns'].append('NULLIFICATION_EFFECT_CONTEXT_NOT_PROJECTED')
                else:
                    delta = effect if polarity else -effect
                    add('NULLIFICATION_CURRENT_TARGET_DELTA', delta - len(facts['selected_cards']),
                        base_effect_points=effect, currently_negated=polarity)
                    row['unknowns'].append('FURTHER_NULLIFICATION_RESPONSES')
            else:
                target = ctx.actor
                amount = 1 + data.get('damage_bonus', 0)
                value = ctx.hp_value(target, amount)
                add('RESPONSE_PREVENT_DAMAGE', value - len(facts['selected_cards']))
                row['unknowns'].append('RESPONSE_TRIGGERED_SKILLS')
                if kind == 'USE_EQUIPMENT':
                    row['unknowns'].extend(['JUDGMENT', 'JUDGMENT_REPLACEMENTS'])
            if facts['selected_name']:
                projection = SkillProjection(observation, ctx.actor, weights)
                projection.project_card_use(action, facts)
                row['terms'].extend(projection.terms); row['skill_chain'].extend(projection.trace)
                row['unknowns'].extend(projection.unknowns)
        elif kind in ('CONTINUE', 'ADVANCE_PHASE', 'START_TURN', 'END_TURN', 'START_MATCH'):
            add('CONTROL_FLOW', 0)
        elif kind == 'DISCARD':
            add('REQUIRED_DISCARD_AND_RESERVE_COST', -len(facts['selected_cards']) - ctx.reserve_cost(action))
        else:
            row['status'] = 'UNASSESSED'; row['unknowns'].append('INTERACTION_EFFECT_NOT_PROJECTED')
        row['score'] = sum(t['points'] for t in row['terms']) if row['status'] == 'ASSESSED' else None
        row['unknowns'] = sorted(set(row['unknowns']))
        rows.append(row)
    from .play_projection import annotate_coverage
    complete_skills = annotate_coverage(rows)
    return {'schema_version': 'play-value/1.1', 'revision': observation['revision'], 'weights': dict(weights),
            'score_kind': 'HEURISTIC_NOT_WIN_PROBABILITY', 'candidates': rows,
            'complete_comparison': all(r['status'] == 'ASSESSED' for r in rows),
            'complete_skill_chain_projection': complete_skills, 'guaranteed_profit': False}


def nullification_context(ctx, action):
    obs = ctx.obs
    window = next((w for w in obs['response_windows'] if w['window_id'] == action['parameters'].get('window_id')), {})
    events = {e['event_id']: e for e in obs.get('public_history', [])}
    current = window.get('source_event'); parity = False; seen = set()
    while current in events and current not in seen:
        seen.add(current); event = events[current]; data = event.get('data', {})
        if event['event_type'] == 'CARD_RESPONSE' and data.get('name') == '无懈可击':
            parity = not parity
            current = data.get('responds_to') or event.get('parent_event')
            continue
        name = data.get('name'); source = event.get('source')
        target = data.get('current_target') or event.get('target') or (data.get('targets') or [None])[0]
        if not name or target not in obs['players']:
            return None, parity
        rule = rule_for(name); ops = {e['op'] for e in rule['effects']}
        if ops == {'DRAW'}:
            return ctx.relation(target) * sum(e['count'] for e in rule['effects']) * ctx.weights['draw'], parity
        if ops == {'RECOVER'}:
            return ctx.relation(target) * min(1, obs['players'][target]['max_hp'] - obs['players'][target]['hp']) * ctx.weights['hp'], parity
        if 'DAMAGE' in ops:
            nature = next(e.get('nature', 'NORMAL') for e in rule['effects'] if e['op'] == 'DAMAGE')
            return ctx.damage(source, target, nature)[0], parity
        if ops == {'SELECT_CARD', 'CARD_MOVE'}:
            obtain = next(e for e in rule['effects'] if e['op'] == 'CARD_MOVE')['to'] == 'CARD_USER_HAND'
            points = -ctx.relation(target) + (ctx.relation(source) if obtain else 0)
            return points, parity
        if rule.get('delayed'):
            success = rule['delayed']['success']
            return (-ctx.relation(target) * 4 if success['op'] == 'SKIP_PHASE' else ctx.damage(None, target, success['nature'], success['amount'])[0]), parity
        if 'REVEAL_DRAW_PILE' in ops:
            return ctx.relation(target), parity
        return None, parity
    return None, parity


def evaluate_skill_choice(ctx, row, action, observation, weights):
    window = observation['decision_window']; params = action['parameters']; answer = params['answer']
    owner = window.get('skill_owner', ctx.actor)
    skill = skill_model(observation, window['skill'])
    event = observation.get('current_event') or {}
    event_data = event.get('data', {})
    source = event.get('source'); target = event.get('target')
    amount = event_data.get('amount', 1)
    projection = SkillProjection(observation, ctx.actor, weights)
    projected_event = {'source': source, 'target': target, 'skill': window['skill'], 'payload': deepcopy(event_data)}
    branch_ir = None
    if skill:
        from 世界模型.skill_branches import resolve
        for branch in skill.get('event_branches', []):
            if branch['timing']['event'] == window['stage'] and branch['activation_type'].startswith('TRIGGERED'):
                branch_ir = resolve(skill['executable_ir'], branch['ir_path'])
                break
    if branch_ir is None:
        # Equipment choices use the same structured card model as the runtime.
        n = next((c.get('effective', c)['name'] for c in observation['players'][owner]['equipment'] if
                  rule_for(c.get('effective', c)['name'])['id'] == window['skill']), None)
        if n is None:
            # Card-trigger IDs are card.<Chinese name> in the runtime.
            n = window['skill'].removeprefix('card.')
        try:
            branches = rule_for(n).get('equipped_branches', [])
        except KeyError:
            branches = []
        cost = len(row['facts']['selected_cards']) + ctx.reserve_cost(action)
        if branches:
            value = -cost
            if any(b['op'] == 'DIFFERENT_GENDER_TARGET_DISCARD_HAND_OR_SOURCE_DRAW' for b in branches) and target in observation['players']:
                value += ctx.relation(owner) * weights['draw'] if observation['players'][target]['hand_count'] == 0 else min(ctx.relation(owner) * weights['draw'], -ctx.relation(target)) if ctx.relation(target) < 0 else max(ctx.relation(owner) * weights['draw'], -ctx.relation(target))
            row['terms'].append({'kind': 'CONDITIONAL_EQUIPMENT_CHOICE', 'points': value,
                                 'branch_contracts': branches})
            row['unknowns'].append('EQUIPMENT_CHOICE_OUTCOME')
        else:
            row['status'] = 'UNASSESSED'; row['unknowns'].append('SKILL_CHOICE_IR_MISSING')
        return
    if window.get('stage')=='MATCH_START':
        from .resource_rhythm_priors import startup_choice
        if startup_choice(ctx,row,branch_ir,owner,answer if isinstance(answer,dict) else {}):return
    if any(e['op']=='DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE' for e in branch_ir['effects']):
        points=-ctx.relation(target) if target in observation['players'] else 0
        row['terms']=[{'kind':'OPTIONAL_TARGET_PRESSURE_WITH_TARGET_BRANCH_CHOICE','points':points}];return
    if any(e['op']=='USE_DECLARED_VIRTUAL_CARD' for e in branch_ir['effects']):
        selected_target=answer.get('target') if isinstance(answer,dict) else None
        if selected_target in observation['players']:
            points=ctx.damage(owner,selected_target,'NORMAL',1+observation['players'][owner].get('wine_bonus',0),True)[0]
            row['terms']=[{'kind':'AUTHORIZED_TRIGGERED_SLASH','points':points}];return
    row['skill_chain'].append({'skill_id': skill['skill_id'], 'owner': owner,
                               'timing': {'event': window['stage']}, 'effect_ops': [e['op'] for e in branch_ir['effects']]})
    arguments = answer if isinstance(answer, dict) else {}
    context = projection.context(owner, skill['skill_id'], projected_event, arguments)
    for effect in branch_ir['effects']:
        op = effect['op']
        if op == 'DISCARD_SELECTED':
            row['terms'].append({'kind': 'SKILL_CHOICE_MATERIAL_COST', 'points': -len(row['facts']['selected_cards']) - ctx.reserve_cost(action)})
            projection.move(row['facts']['selected_cards'])
        elif op == 'GAIN_SELECTED':
            recipient = projection.value(effect['player'], context)
            points = 0
            for material in row['facts']['selected_cards']:
                prior_owner = material.get('owner') or material.get('reference', {}).get('hidden_hand', {}).get('owner')
                if prior_owner in observation['players']:
                    points += ctx.relation(recipient) - ctx.relation(prior_owner)
            row['terms'].append({'kind': 'SKILL_GAIN_SELECTED_TEAM_NET', 'points': points})
        elif op == 'EVENT_ADD' and effect['field'] == 'amount' and target in observation['players']:
            value = effect['value']
            # Already-lethal damage gains no extra resource value from overkill.
            incremental = 0 if observation['players'][target]['hp'] <= amount else ctx.hp_value(target, amount + value) - ctx.hp_value(target, amount)
            row['terms'].append({'kind': 'INCREMENTAL_DAMAGE', 'points': -ctx.relation(target) * incremental})
        elif op in ('TRANSFER_DAMAGE_TO_CHOSEN_OTHER', 'REDIRECT_TO_CHOSEN_IN_OWNER_RANGE', 'REDIRECT_TO_OWNER'):
            recipient = owner if op == 'REDIRECT_TO_OWNER' else arguments.get('target')
            if recipient in observation['players'] and target in observation['players']:
                delta = ctx.relation(target) * ctx.hp_value(target, amount) - ctx.relation(recipient) * ctx.hp_value(recipient, amount)
                row['terms'].append({'kind': 'DAMAGE_REDIRECT_TEAM_NET', 'points': delta, 'from': target, 'to': recipient})
        elif op == 'POST_DAMAGE_LOST_HP_DRAW':
            recipient = arguments.get('target')
            if recipient in observation['players']:
                player = observation['players'][recipient]
                if player['hp'] > amount:
                    count = min(player['max_hp'], player['max_hp'] - player['hp'] + amount)
                    row['terms'].append({'kind': 'POST_DAMAGE_DRAW_IF_SURVIVES', 'points': ctx.relation(recipient) * count * weights['draw']})
                else:
                    row['unknowns'].append('POST_DAMAGE_REWARD_REQUIRES_RESCUE')
        elif op == 'JUDGE_BRANCH':
            branches = []
            for branch in effect['branches']:
                for consequence in branch['effects']:
                    if consequence['op'] == 'DAMAGE':
                        recipient = arguments.get('target', owner)
                        points = ctx.damage(owner, recipient, consequence.get('nature', 'NORMAL'), consequence['amount'])[0]
                        branches.append({'condition': branch['condition'], 'target': recipient, 'points': points})
                    else:
                        row['unknowns'].append('JUDGMENT_BRANCH_EFFECT:' + consequence['op'])
            if branches:
                row['branches'].extend(branches)
                row['terms'].append({'kind': 'CONDITIONAL_JUDGMENT_DAMAGE', 'points': max(b['points'] for b in branches)})
            row['unknowns'].extend(['JUDGMENT', 'JUDGMENT_REPLACEMENTS'])
        elif op == 'JIEMING_DRAW_TO':
            recipient = arguments.get('target')
            if recipient in observation['players']:
                player = observation['players'][recipient]
                limit = min(effect['maximum'], player['max_hp'])
                missing = max(0, limit - player['hand_count'])
                row['terms'].append({'kind': 'HAND_REFILL_TEAM_NET',
                                     'points': ctx.relation(recipient) * missing * weights['draw'],
                                     'cards': missing})
            else:
                row['unknowns'].append('REFILL_TARGET_MISSING')
        elif op == 'NIRVANA_RESOLVE':
            # Survival plus a full hand outweighs the discarded board and the
            # once-per-match use; the fire-damage rider is left as a note.
            points = weights['hp'] * max(1, effect['recover_to']) + weights['dying_exposure']
            row['terms'].append({'kind': 'SELF_RESCUE_FROM_DYING', 'points': points,
                                 'recover_to': effect['recover_to']})
            row['unknowns'].append('FIRE_NATURE_RIDER_NOT_PROJECTED')
        elif op == 'SHUANGXIONG_REPLACE':
            # One card gained instead of the normal two, but the reveal also
            # improves card quality and unlocks an extra duel-like attack this
            # turn once the hand holds an off-colour card.
            hand = observation['players'][owner]['hand_count']
            premium = 0.5 * weights['hp'] if hand >= 2 else 0
            row['terms'].append({'kind': 'REPLACE_PHASE_DRAW_WITH_REVEAL',
                                 'points': (1 - 2) * weights['card'] + premium,
                                 'conversion_premium': premium})
            row['unknowns'].extend(['REVEALED_COLOUR_UNKNOWN', 'DUEL_CONVERSION_USES_UNKNOWN'])
        elif op in ('REPLACE_JUDGMENT_WITH_PLAYED_HAND', 'REPLACE_JUDGMENT_WITH_PLAYED_CARD'):
            before = judgment_value(ctx, event, event_data.get('current_card_effective', {}))
            selected = next(iter(ctx.material_ids(action)), None)
            card = ctx.cards.get(selected, {})
            after_card = deepcopy(card.get('printed', card.get('card', {})))
            subject = event.get('target')
            from .play_projection import skills
            for current_skill in skills(observation, subject):
                for prop in current_skill.get('executable_ir', {}).get('card_properties', []):
                    if after_card.get(prop['property']) == prop['from']:
                        after_card[prop['property']] = prop['to']
            after_card['color'] = 'black' if after_card.get('suit') in ('spade', 'club') else 'red'
            after = judgment_value(ctx, event, after_card)
            if before is None or after is None:
                row['unknowns'].append('JUDGMENT_PURPOSE_NOT_PROJECTED')
                row['status'] = 'UNASSESSED'
            else:
                cost = len(row['facts']['selected_cards']) + ctx.reserve_cost(action)
                gain_old = ctx.relation(owner) if effect.get('old_destination') == 'HAND' else 0
                row['terms'].append({'kind': 'JUDGMENT_REPLACEMENT_DELTA', 'points': after - before - cost + gain_old,
                                     'before_points': before, 'after_points': after, 'old_card_gain': gain_old})
                projection.move(row['facts']['selected_cards'])
            row['unknowns'].append('SUBSEQUENT_JUDGMENT_REPLACEMENTS')
        elif op in ('GAIN_JUDGMENT', 'GAIN_LAST_JUDGMENT'):
            row['terms'].append({'kind': 'GAIN_REVEALED_JUDGMENT', 'points': ctx.relation(owner)})
        else:
            projection.effects([effect], context, ['effects'])
    row['terms'].extend(projection.terms)
    row['skill_chain'].extend(projection.trace)
    row['unknowns'].extend(projection.unknowns)


def judgment_value(ctx, event, attributes):
    """Value a revealed judgment outcome, without a guessed suit distribution."""
    purpose = event.get('data_context', {}).get('purpose', {})
    subject = event.get('target')
    if subject not in ctx.obs['players']:
        return None

    def matches(condition):
        return all((attributes.get('suit') != v if k == 'suit_not' else
                    isinstance(attributes.get('rank'), int) and v[0] <= attributes['rank'] <= v[1] if k == 'rank_between' else
                    attributes.get(k) == v) for k, v in condition.items())

    if purpose.get('kind') == 'DELAYED_TRICK':
        rule = rule_for(purpose['name'])['delayed']
        if not matches(rule['condition']):
            return 0
        success = rule['success']
        return -ctx.relation(subject) * 4 if success['op'] == 'SKIP_PHASE' else ctx.damage(None, subject, success['nature'], success['amount'])[0]
    if purpose.get('kind') == 'EQUIPMENT' and purpose.get('name') == '八卦阵':
        return ctx.relation(subject) * ctx.hp_value(subject, 1) if matches(purpose['condition']) else 0
    if purpose.get('kind') == 'SKILL':
        skill = skill_model(ctx.obs, purpose.get('source_skill'))
        if skill is None:
            return None
        ir = skill['executable_ir']; owner = purpose.get('source_player')
        projection = SkillProjection(ctx.obs, ctx.actor, ctx.weights)
        context = projection.context(owner, skill['skill_id'], {'source': owner, 'target': subject, 'payload': {}}, {'target': subject})
        context['judgment'] = attributes
        total = 0; recognized = False
        for hook in ([ir] if 'stage' in ir else []) + ir.get('listeners', []):
            for effect in hook.get('effects', []):
                if effect['op'] == 'JUDGE_BRANCH':
                    for branch in effect['branches']:
                        if projection.value(branch['condition'], context) is not True:
                            continue
                        for consequence in branch['effects']:
                            if consequence['op'] == 'DAMAGE':
                                recognized = True
                                total += ctx.damage(owner, subject, consequence.get('nature', 'NORMAL'), consequence['amount'])[0]
                            elif consequence['op'] == 'GAIN_LAST_JUDGMENT':
                                recognized = True; total += ctx.relation(owner)
                    # A failed branch has zero effect and is a known outcome too.
                    if any(c['op'] == 'DAMAGE' for b in effect['branches'] for c in b['effects']):
                        recognized = True
                elif effect['op'] == 'JUDGE_WHILE':
                    recognized = True
                    if projection.value(effect['condition'], context) is True:
                        total += ctx.relation(owner)
        return total if recognized else None
    return None


def choose_effect(observation, actions, weights):
    if not actions or any(a['actor'] != observation['viewer'] or a['revision'] != observation['revision'] for a in actions):
        raise ValueError('empty_or_stale_candidates')
    evaluation = evaluate_interactions(observation, actions, weights)
    rows = [r for r in evaluation['candidates'] if r['score'] is not None]
    if not rows:
        raise ValueError('no_assessed_interaction')
    winner = max(rows, key=lambda r: (r['score'], r['type'] == 'PASS', -len(r['unknowns']), r['action_id']))
    evaluation['chosen_action_id'] = winner['action_id']
    return deepcopy(next(a for a in actions if a['action_id'] == winner['action_id'])), evaluation
