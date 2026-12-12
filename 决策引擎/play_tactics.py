"""Conditional card/interaction accounts derived from runtime card and skill IR."""
from copy import deepcopy

from 世界模型.card_models import rule_for
from 世界模型.action_context import action_facts, skill_model
from .play_projection import SkillProjection, skills, query

SLASH = {'杀', '火杀', '雷杀'}


def card_name(card):
    return card.get('effective', card).get('name')


class Tactics:
    def __init__(self, observation, actions, weights):
        self.obs, self.actions, self.weights = observation, actions, weights
        self.actor = observation['viewer']
        self.own = observation['players'][self.actor]
        self.cards = {}
        for pid, p in observation['players'].items():
            for zone in ('hand', 'equipment', 'judge'):
                for c in p.get(zone, []):
                    self.cards[c['uid']] = {'owner': pid, 'zone': zone, 'card': c.get('effective', c), 'printed': c, 'uid': c['uid']}
        # Public processing/revealed cards are addressable; hidden-hand refs remain opaque.
        for event in observation.get('public_history', []):
            for c in event.get('data', {}).get('cards', []):
                self.cards.setdefault(c['uid'], {'owner': None, 'zone': 'public', 'card': c, 'uid': c['uid']})
        for c in observation.get('private_view', []):
            self.cards[c['uid']] = {'owner': self.actor, 'zone': 'private_view', 'card': c, 'uid': c['uid']}

    def relation(self, pid):
        return 1 if self.obs['players'][pid]['team'] == self.own['team'] else -1

    def hp_value(self, pid, amount):
        return amount * self.weights['hp'] + (self.weights['dying_exposure'] if self.obs['players'][pid]['hp'] <= amount else 0)

    def damage(self, source, target, nature='NORMAL', amount=1, slash=False, color=None, state=None):
        obs = state or self.obs
        amount+=sum(m['value'] for m in obs.get('skill_turn_marks',[]) if m['player']==source and m['mark']=='next_damage_bonus')
        p = obs['players'][target]
        weapons = {card_name(c) for c in obs['players'][source]['equipment']} if source else set()
        ignore = bool(source and (query(obs, source, 'ignore_armor', False) or '青釭剑' in weapons))
        armor = {card_name(c) for c in p['equipment']}
        if slash and not ignore and ('藤甲' in armor and nature == 'NORMAL' or '仁王盾' in armor and color == 'black'):
            return 0, [], []
        if slash and '古锭刀' in weapons and p['hand_count'] == 0:
            amount += 1
        if not ignore and nature == 'FIRE' and '藤甲' in armor:
            amount += 1
        if not ignore and '白银狮子' in armor:
            amount = min(amount, 1)
        victims = [target]
        if nature != 'NORMAL' and p['chained']:
            victims += [pid for pid in obs['seat_order'] if pid != target and obs['players'][pid]['alive'] and obs['players'][pid]['chained']]
        total = 0; details = []; unknowns = []
        for pid in victims:
            hit = amount
            # Runtime armor bypass is a source rule query, including propagated damage.
            equipment = {card_name(c) for c in obs['players'][pid]['equipment']}
            if pid != target and not ignore:
                if nature == 'FIRE' and '藤甲' in equipment:
                    hit += 1
                if '白银狮子' in equipment:
                    hit = min(hit, 1)
            total -= self.relation(pid) * self.hp_value(pid, hit)
            details.append({'player_id': pid, 'amount': hit, 'nature': nature})
        return total, details, unknowns

    def visible_response_count(self, pid, requested, exclude=()):
        p = self.obs['players'][pid]
        if 'hand' not in p and p['hand_count']:
            return None
        result = 0
        for c in p.get('hand', []) + p['equipment']:
            if c['uid'] in exclude:
                continue
            n = card_name(c)
            in_hand = any(h['uid'] == c['uid'] for h in p.get('hand', []))
            possible = in_hand and (n == requested or requested == '杀' and n in SLASH)
            for skill in skills(self.obs, pid):
                conversion = skill.get('executable_ir', {}).get('conversion')
                if not conversion or conversion.get('count') != 1:
                    continue
                if ('HAND' if in_hand else 'EQUIPMENT') not in conversion['zones']:
                    continue
                eff = c.get('effective', c)
                if conversion.get('suit') and conversion['suit'] != eff.get('suit') or conversion.get('color') and conversion['color'] != eff.get('color'):
                    continue
                output = conversion.get('name_map', {}).get(n) if conversion.get('name_map') else conversion['outputs'][0]
                possible |= output == requested or requested == '杀' and output in SLASH
            result += int(possible)
        return result

    def material_ids(self, action):
        params = action['parameters']
        if isinstance(params.get('answer'), dict):
            params = params['answer']
        uid = params.get('uid', params.get('card'))
        return set(c for c in params.get('cards', params.get('uids', [])) if isinstance(c, str)) | ({uid} if isinstance(uid, str) else set())

    def reserve_cost(self, action):
        selected = self.material_ids(action)
        used = [self.cards[c]['card']['name'] for c in selected if c in self.cards and self.cards[c]['owner'] == self.actor]
        remaining = [card_name(c) for c in self.own.get('hand', []) if c['uid'] not in selected]
        return (self.weights['keep_dodge'] if '闪' in used and '闪' not in remaining else 0) + sum(n in ('桃', '酒') for n in used) * self.weights['keep_rescue']

    def self_rescue_cost(self, amount):
        needed = max(0, amount - self.own['hp'] + 1)
        available = [c for c in self.own.get('hand', []) if card_name(c) in ('桃', '酒')]
        if needed and len(available) >= needed:
            return needed * (self.weights['card'] + self.weights['keep_rescue']), needed
        return None

    def removal(self, material, obtain, excluded=()):
        pid = material['owner']; zone = material['zone']; c = material['card']; n = c['name']
        sign = self.relation(pid)
        value = -sign  # One card leaves the target's control.
        if obtain:
            value += 1
        unknowns = []; routes = []
        if zone == 'judge':
            rule = rule_for(n)
            if rule.get('delayed', {}).get('success', {}).get('op') == 'SKIP_PHASE':
                value += sign * 4
            else:
                unknowns.append('LIGHTNING_JUDGMENT_AND_PASSING')
        if zone == 'equipment':
            if n == '白银狮子':
                value += sign * min(1, self.obs['players'][pid]['max_hp'] - self.obs['players'][pid]['hp']) * self.weights['hp']
            state = deepcopy(self.obs)
            state['players'][pid]['equipment'] = [e for e in state['players'][pid]['equipment'] if e['uid'] != material['uid']]
            if c.get('category')=='坐骑（+1）':
                for source,distances in state['distances'].items():
                    if source!=pid and pid in distances:distances[pid]=max(1,distances[pid]-1)
            # Compare the same currently legal follow-up before and after removal.
            for action in self.actions:
                facts = action_facts(self.obs, action)
                if facts['selected_name'] not in SLASH or self.material_ids(action) & set(excluded):
                    continue
                if action['parameters'].get('targets') != [pid] or sign > 0:
                    continue
                nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(facts['selected_name'], 'NORMAL')
                color = self.action_color(facts)
                before = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, color)[0]
                after = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, color, state)[0]
                if after > before:
                    routes.append({'action_id': action['action_id'], 'incremental_points': after - before})
            # During SELECT_CARD no Slash is legal until selection settles. Derive
            # a conditional follow-up from visible materials and public rule queries;
            # it is evidence only, never added to the legal action list.
            phase = self.obs['phase']['number']
            used = next((r['value'] for r in self.obs['usage_counters'] if r['key'] == [self.actor, 'slash', 'phase', phase]), 0)
            limit = self.own['rules']['slash_limit']
            old_range = query(self.obs, self.actor, 'slash_distance_unlimited', False) or self.obs['distances'].get(self.actor, {}).get(pid, 99) <= self.own['rules']['attack_range']
            in_range = query(state, self.actor, 'slash_distance_unlimited', False) or state['distances'].get(self.actor, {}).get(pid, 99) <= self.own['rules']['attack_range']
            if sign < 0 and in_range and (limit is None or used < limit):
                for c in self.own.get('hand', []):
                    name = card_name(c)
                    if name not in SLASH or c['uid'] in excluded:
                        continue
                    eff = c.get('effective', c)
                    color = eff.get('color') or ('black' if eff['suit'] in ('spade', 'club') else 'red')
                    nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(name, 'NORMAL')
                    before = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, color)[0] if old_range else 0
                    after = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, color, state)[0]
                    delta=after-before-(0 if old_range else 1)
                    if delta > 0:
                        routes.append({'proposed_material': c['uid'], 'target': pid,
                                       'incremental_points': delta, 'executable_sequence': False})
            if routes:
                value += max(r['incremental_points'] for r in routes)
                unknowns.append('REMOVE_THEN_ATTACK_REPLAN')
        return value, routes, unknowns

    def action_color(self, facts):
        colors = []
        for material in facts['selected_cards']:
            c = material.get('card', {})
            colors.append(c.get('color') or ('black' if c.get('suit') in ('spade', 'club') else 'red' if c.get('suit') in ('heart', 'diamond') else None))
        return colors[0] if colors and len(set(colors)) == 1 else None

    def removable(self, target):
        rows = [m for m in self.cards.values() if m['owner'] == target and m['zone'] in ('hand', 'equipment', 'judge')]
        if 'hand' not in self.obs['players'][target] and self.obs['players'][target]['hand_count']:
            rows.append({'owner': target, 'zone': 'hand', 'card': {'name': 'UNKNOWN'}, 'uid': None})
        return rows

    def virtual_reward(self, owner, allowed, state):
        options = []
        player = state['players'][owner]
        if '桃' in allowed and player['hp'] < player['max_hp']:
            options.append((self.relation(owner) * self.weights['hp'], {'name': '桃', 'targets': [owner]}))
        phase = state['phase']['number']
        used = next((r['value'] for r in state['usage_counters'] if r['key'] == [owner, 'slash', 'phase', phase]), 0)
        limit = player['rules']['slash_limit']
        if limit is None or used < limit:
            for pid, target in state['players'].items():
                if pid == owner or not target['alive'] or self.relation(pid) == self.relation(owner):
                    continue
                if not query(state, owner, 'slash_distance_unlimited', False) and state['distances'].get(owner, {}).get(pid, 99) > player['rules']['attack_range']:
                    continue
                for name in allowed:
                    if name not in SLASH:
                        continue
                    nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(name, 'NORMAL')
                    score, _, _ = self.damage(owner, pid, nature, 1 + player.get('wine_bonus', 0), True, None, state)
                    options.append((score, {'name': name, 'targets': [pid]}))
        if not options:
            return 0, []
        score, reward = max(options, key=lambda item: item[0])
        return max(0, score), [reward]

    def enrich(self, row, action):
        """Mutate only an evaluation row; the observation remains unchanged."""
        facts = row['facts']; name = facts['selected_name']; targets = [t['player_id'] for t in facts['targets']]
        rule = rule_for(name) if name else None
        ops = {e['op'] for e in rule['effects']} if rule else set()
        row['branches'] = []
        row['skill_chain'] = []

        def replace(points, kind, **data):
            row['terms'] = [{'kind': kind, 'points': points, **data}]
            row['status'] = 'ASSESSED'

        cost = len(facts['selected_cards'])
        active_card = action['type'] in ('USE_CARD', 'USE_SKILL_CARD', 'USE_WEAPON_CARD', 'FOLLOWUP_SLASH')
        if active_card and rule:
            if ops == {'SELECT_CARD', 'CARD_MOVE'}:
                obtain = next(e for e in rule['effects'] if e['op'] == 'CARD_MOVE')['to'] == 'CARD_USER_HAND'
                choices = []
                for material in self.removable(targets[0]):
                    points, routes, unknowns = self.removal(material, obtain, self.material_ids(action))
                    choices.append({'zone': material['zone'], 'uid': material['uid'], 'points': points, 'routes': routes})
                    row['unknowns'].extend(unknowns)
                replace(-cost + max((c['points'] for c in choices), default=0), 'CONDITIONAL_CARD_REMOVAL', choices=choices)
                row['unknowns'].append('NULLIFICATION_AND_CARD_SELECTION')
            elif ops == {'CARD_MOVE'} and rule.get('delayed'):
                success = rule['delayed']['success']
                if success['op'] == 'SKIP_PHASE':
                    value = -self.relation(targets[0]) * 4
                    replace(-cost + value, 'CONDITIONAL_PHASE_DENIAL')
                    row['branches'] = [{'condition': rule['delayed']['condition'], 'effect': success, 'points': value},
                                       {'condition': 'JUDGMENT_FAILS_OR_NULLIFIED', 'points': 0}]
                else:
                    replace(-cost, 'DELAYED_LIGHTNING_UNRESOLVED')
                    row['branches'] = [{'target': pid, 'condition': rule['delayed']['condition'],
                                        'points': self.damage(None, pid, 'THUNDER', 3)[0]}
                                       for pid, p in self.obs['players'].items() if p['alive']]
                row['unknowns'].extend(['JUDGMENT', 'REPLACEMENT', 'NULLIFICATION', 'FUTURE_PHASE_NOT_REALIZED'])
            elif ops == {'DAMAGE'} and name in ('南蛮入侵', '万箭齐发', '决斗'):
                # AOE/决斗：每个目标“未打出杀/闪”时各掉 1 点；按条件收益估，
                # 对自己人记负分（南蛮/万箭会打到队友）。
                requested = '闪' if name == '万箭齐发' else '杀'
                victims = targets[:1] if name == '决斗' else targets
                details = []
                total = 0
                for pid in victims:
                    points = -self.relation(pid) * self.hp_value(pid, 1)
                    total += points
                    details.append({'target': pid, 'points': points, 'requested': requested})
                replace(-cost + total, 'CONDITIONAL_AOE_DAMAGE', targets=details)
                row['unknowns'].extend(['RESPONSE_OUTCOME', 'NULLIFICATION'])
            elif 'USE_SLASH' in ops:
                holder, victim = targets
                weapon = next((c for c in self.obs['players'][holder]['equipment'] if c['category'] == '武器'), None)
                transfer = 1 - self.relation(holder) if weapon else 0
                material_cost = -self.relation(holder)
                hit = self.damage(holder, victim, slash=True)[0] + material_cost
                defended = material_cost - self.relation(victim)
                responses = self.visible_response_count(holder, '杀')
                value = transfer if responses == 0 else min(transfer, hit, defended) if self.relation(holder) < 0 else max(transfer, min(hit, defended))
                replace(-cost + value, 'BORROWED_WEAPON_TEAM_BRANCHES')
                row['branches'] = [{'condition': 'NO_SLASH_USED', 'points': transfer}, {'condition': 'SLASH_USED_AND_HITS', 'points': hit},
                                   {'condition': 'SLASH_USED_AND_DEFENDED', 'points': defended}]
                row['unknowns'].extend(['HOLDER_CHOOSES_RESPONSE', 'VICTIM_RESPONSE', 'NULLIFICATION'])
            elif 'REVEAL_HAND_CARD' in ops:
                paid_ids = self.material_ids(action)
                payers = [c for c in self.own.get('hand', []) if c['uid'] not in paid_ids]
                suits = {c.get('effective', c)['suit'] for c in payers}
                victim = targets[0]
                visible = self.obs['players'][victim].get('hand')
                can_match = bool(suits) and (visible is None or all(c.get('effective', c)['suit'] in suits for c in visible))
                hit = self.damage(self.actor, victim, 'FIRE')[0] - 1 if can_match else 0
                replace(-cost + max(0, hit), 'FIRE_ATTACK_REVEAL_THEN_OPTIONAL_PAYMENT')
                row['branches'] = [{'condition': 'NO_MATCH_OR_DECLINE_OR_NULLIFIED', 'points': 0},
                                   {'condition': 'MATCH_AND_PAY_AND_DAMAGE', 'points': hit, 'available_suits': sorted(suits)}]
                row['unknowns'].extend(['REVEALED_SUIT', 'NULLIFICATION', 'PAYMENT_OPPORTUNITY_COST'])
            elif 'REVEAL_DRAW_PILE' in ops:
                net = sum(self.relation(pid) for pid, p in self.obs['players'].items() if p['alive'])
                replace(-cost + net, 'HARVEST_TEAM_CARD_NET')
                row['unknowns'].extend(['HARVEST_ORDER_AND_CARD_QUALITY', 'NULLIFICATION_PER_TARGET'])
            elif ops == {'DAMAGE'} and name not in SLASH:
                if rule['response'].get('alternating'):
                    victim = targets[0]
                    count = self.visible_response_count(victim, '杀')
                    own_count = self.visible_response_count(self.actor, '杀', self.material_ids(action))
                    required = query(self.obs, victim, 'duel_response_count', 1)
                    # Unknown opponent resources can defeat a player with no reply.
                    value = self.damage(self.actor, victim)[0] if count == 0 else self.damage(victim, self.actor)[0] if not own_count else 1
                    replace(-cost + value, 'ALTERNATING_DUEL_RESPONSES', own_slash_count=own_count, opponent_slash_count=count,
                            replies_required=required)
                    row['branches'] = [{'condition': 'TARGET_FAILS_RESPONSE', 'points': self.damage(self.actor, victim)[0]},
                                       {'condition': 'SOURCE_FAILS_RESPONSE', 'points': self.damage(victim, self.actor)[0]}]
                    row['unknowns'].extend(['ALTERNATING_RESPONSES_AND_MATERIAL_COST', 'NULLIFICATION'])
                else:
                    value = 0
                    for pid, p in self.obs['players'].items():
                        if not p['alive'] or pid == self.actor:
                            continue
                        blocked = any(card_name(c) == '藤甲' for c in p['equipment'])
                        hit = 0 if blocked else self.damage(self.actor, pid)[0]
                        count = self.visible_response_count(pid, rule['response']['card_names'][0])
                        # A used enemy response is +1 team card, an allied response -1.
                        points = -self.relation(pid) if count else hit
                        value += points
                        row['branches'].append({'target': pid, 'condition': 'RESPONSE_OR_DAMAGE', 'hit_points': hit,
                                                'visible_response_count': count, 'points': points})
                    replace(-cost + value, 'ASSAULT_TEAM_NET')
                    row['unknowns'].extend(['RESPONSES', 'NULLIFICATION_PER_TARGET', 'POST_DAMAGE_SKILLS'])
            elif 'TOGGLE_CHAIN' in ops and targets:
                state = deepcopy(self.obs)
                for pid in targets:
                    state['players'][pid]['chained'] = not state['players'][pid]['chained']
                routes = []
                for followup in self.actions:
                    f = action_facts(self.obs, followup)
                    if f['selected_name'] not in ('火杀', '雷杀') or len(f['targets']) != 1:
                        continue
                    pid = f['targets'][0]['player_id']; nature = 'FIRE' if f['selected_name'] == '火杀' else 'THUNDER'
                    before = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, self.action_color(f))[0]
                    after = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, self.action_color(f), state)[0]
                    if after > before:
                        routes.append({'action_id': followup['action_id'], 'incremental_points': after - before})
                value = max((r['incremental_points'] for r in routes), default=0)
                # Unchaining allies protects against public elemental pressure.
                unchain = sum(self.relation(pid) for pid in targets if self.obs['players'][pid]['chained'])
                replace(-cost + max(value, unchain), 'CHAIN_TOGGLE_ROUTE', routes=routes)
                row['unknowns'].append('CHAIN_FOLLOWUP_REPLAN')
            elif 'WINE_NEXT_SLASH_BONUS' in ops and row['status'] != 'ASSESSED':
                replace(-cost, 'WINE_WITHOUT_CURRENT_FOLLOWUP')
                row['unknowns'].append('FUTURE_ATTACK_NOT_AVAILABLE')

            if name in SLASH:
                state = deepcopy(self.obs); value = 0; hits = []
                nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(name, 'NORMAL')
                if action['parameters'].get('weapon_options', {}).get('fan'):
                    nature = 'FIRE'
                for pid in targets:
                    points, victims, unknowns = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, self.action_color(facts), state)
                    value += points; hits += victims; row['unknowns'].extend(unknowns)
                    for v in victims:
                        if nature != 'NORMAL':
                            state['players'][v['player_id']]['chained'] = False
                    row['branches'].append({'condition': 'TARGET_RESPONSE_FAILS', 'target': pid, 'damage': victims, 'points': points})
                reserve_terms = [t for t in row['terms'] if t['kind'] in ('LAST_DODGE_OPPORTUNITY_COST', 'RESCUE_MATERIAL_OPPORTUNITY_COST', 'PUBLIC_ARMOR_PREVENTION')]
                replace(-cost + value, 'SEQUENTIAL_SLASH_TEAM_NET', damage=hits)
                row['terms'].extend(reserve_terms)
                row['unknowns'] = [u for u in row['unknowns'] if u != 'MULTI_TARGET_SEQUENTIAL_STATE_CHANGES']
                row['unknowns'].extend(['RESPONSES', 'RESCUE_AND_TERMINAL_STOP', 'SKILL_DAMAGE_AND_COUNTERATTACK'])

            if 'EQUIP' in ops:
                old = [c for c in self.own['equipment'] if c['category'] == rule['category']]
                points = self.weights['equip_empty_slot'] if not old else -1
                if old and card_name(old[0]) == '白银狮子':
                    points += min(1, self.own['max_hp'] - self.own['hp']) * self.weights['hp']
                replace(points, 'EQUIPMENT_REPLACEMENT_AND_RECOVERY')
                self.equipment_routes(row, action, rule)

            projection = SkillProjection(self.obs, self.actor, self.weights)
            projection.virtual_reward = self.virtual_reward
            projection.project_card_use(action, facts)
            if name in SLASH:
                for pid in targets:
                    target_event = {'source': self.actor, 'target': pid, 'skill': None,
                                    'payload': {'card_view': {'name': name, 'category': rule['category'],
                                                              'color': self.action_color(facts)}}}
                    projection.emit('BECOME_TARGET_CONFIRMING', target_event)
                    projection.emit('TARGET_CONFIRMED', target_event)
                    row['branches'].append({'condition': 'TARGET_CONFIRMED', 'target': pid,
                                            'flags': {k: v for k, v in target_event['payload'].items() if k != 'card_view'}})
                for victim in next((t.get('damage', []) for t in row['terms'] if t['kind'] == 'SEQUENTIAL_SLASH_TEAM_NET'), []):
                    pid = victim['player_id']; amount = victim['amount']
                    damage_event = {'source': self.actor, 'target': pid, 'skill': None,
                                    'payload': {'amount': amount, 'final_amount': amount, 'card_use': True,
                                                'card_view': {'name': name, 'category': rule['category']}}}
                    projection.emit('DAMAGE_CAUSING', damage_event)
                    projection.emit('DAMAGE_RECEIVING', damage_event)
                    projection.obs['players'][pid]['hp'] -= amount
                    projection.emit('AFTER_DAMAGE', damage_event)
                    if projection.obs['players'][pid]['hp'] <= 0:
                        row['unknowns'].append('POST_DAMAGE_SKILLS_DEFERRED_UNTIL_RESCUE')
            if 'EQUIP' in ops:
                old = [c for c in self.own['equipment'] if c['category'] == rule['category']]
                if old:
                    projection.move([{'owner': self.actor, 'zone': 'equipment', 'card': c.get('effective', c)} for c in old])
            row['terms'].extend(projection.terms)
            row['skill_chain'].extend(projection.trace)
            row['unknowns'].extend(projection.unknowns)

        if action['type'] == 'ACTIVATE_SKILL':
            self.active_skill(row, action)
            ir = (skill_model(self.obs, action['parameters']['skill']) or {}).get('executable_ir', {})
            for index, effect in enumerate(ir.get('effects', [])):
                if effect['op'] == 'LOSE_HP' and self.own['hp'] <= effect['amount']:
                    row['terms'] = [t for t in row['terms'] if t['kind'] != 'SKILL_DRAW']
                    row['unknowns'].append('DYING_BEFORE_FUTURE_SKILL_EFFECTS')
                    break
        if name in SLASH:
            self.counter_risks(row, action)
        if row['status'] == 'ASSESSED':
            row['unknowns'] = [u for u in row['unknowns'] if u not in ('UNSUPPORTED_EFFECT_COMPARISON', 'UNSUPPORTED_SKILL_EFFECT')]
        row['unknowns'] = sorted(set(row['unknowns']))
        row['score'] = sum(t['points'] for t in row['terms']) if row['status'] == 'ASSESSED' else None

    def equipment_routes(self, row, action, rule):
        if rule['category'] not in ('武器', '坐骑（-1）'):
            return
        state = deepcopy(self.obs)
        own = state['players'][self.actor]
        card = next((c for c in self.own.get('hand', []) if c['uid'] == action['parameters'].get('uid')), None)
        if card is None:
            return
        own['equipment'] = [c for c in own['equipment'] if c['category'] != rule['category']] + [card]
        phase = self.obs['phase']['number']
        used = next((r['value'] for r in self.obs['usage_counters'] if r['key'] == [self.actor, 'slash', 'phase', phase]), 0)
        old_limit = self.own['rules']['slash_limit']
        new_limit = None if any(b['op'] == 'SLASH_LIMIT_UNBOUNDED' for b in rule.get('equipped_branches', [])) else old_limit
        new_range = rule.get('attack_range', self.own['rules']['attack_range'])
        routes = []
        for material in self.own.get('hand', []):
            name = card_name(material)
            if name not in SLASH:
                continue
            eff = material.get('effective', material)
            color = eff.get('color') or ('black' if eff.get('suit') in ('spade', 'club') else 'red')
            nature = {'火杀': 'FIRE', '雷杀': 'THUNDER'}.get(name, 'NORMAL')
            for pid, victim in self.obs['players'].items():
                if not victim['alive'] or self.relation(pid) > 0:
                    continue
                distance = self.obs['distances'][self.actor][pid]
                old_reachable = query(self.obs, self.actor, 'slash_distance_unlimited', False) or distance <= self.own['rules']['attack_range']
                new_reachable = query(state, self.actor, 'slash_distance_unlimited', False) or distance - int(rule['category'] == '坐骑（-1）') <= new_range
                old_available = (old_limit is None or used < old_limit) and old_reachable
                new_available = (new_limit is None or used < new_limit) and new_reachable
                before = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, color)[0] if old_available else 0
                after = self.damage(self.actor, pid, nature, 1 + self.own.get('wine_bonus', 0), True, color, state)[0] if new_available else 0
                incremental = after - before - (1 if not old_available else 0)
                if incremental > 0:
                    routes.append({'material': material['uid'], 'target': pid, 'incremental_points': incremental,
                                   'requires_revalidation': True, 'executable_sequence': False})
        if routes:
            row['terms'].append({'kind': 'EQUIPMENT_UNLOCKS_ATTACK_ROUTE', 'points': max(r['incremental_points'] for r in routes), 'routes': routes})
            row['unknowns'].append('EQUIP_THEN_ATTACK_RESPONSE_AND_REPLAN')

    def counter_risks(self, row, action):
        risks = []
        for target in row['facts']['targets']:
            pid = target['player_id']
            flags = next((b['flags'] for b in row['branches'] if b.get('condition') == 'TARGET_CONFIRMED' and b.get('target') == pid), {})
            bypass = query(self.obs, self.actor, 'ignore_armor', False) or any(card_name(c) == '青釭剑' for c in self.own['equipment'])
            dodge_possible = not (flags.get('no_dodge') or flags.get('no_response')) and (
                self.visible_response_count(pid, '闪') != 0 or not bypass and any(card_name(c) == '八卦阵' for c in self.obs['players'][pid]['equipment']))
            for skill in skills(self.obs, pid):
                ir = skill.get('executable_ir', {})
                hooks = ([ir] if 'stage' in ir else []) + ir.get('listeners', [])
                for hook in hooks:
                    stage = hook['stage']
                    if stage not in ('CARD_USING', 'CARD_PLAYING', 'AFTER_DAMAGE'):
                        continue
                    if stage in ('CARD_USING', 'CARD_PLAYING') and not dodge_possible:
                        continue
                    projection = SkillProjection(self.obs, self.actor, self.weights)
                    event = {'source': pid if stage != 'AFTER_DAMAGE' else self.actor,
                             'target': pid, 'skill': None,
                             'payload': {'card_view': {'name': '闪' if stage != 'AFTER_DAMAGE' else row['facts']['selected_name']}}}
                    condition = projection.value(hook['when'], projection.context(pid, skill['skill_id'], event))
                    if condition is False:
                        continue
                    for effect in hook['effects']:
                        if effect['op'] != 'JUDGE_BRANCH':
                            continue
                        for branch in effect['branches']:
                            for outcome in branch['effects']:
                                if outcome['op'] == 'DAMAGE' and outcome.get('target') == {'ref': 'args.target'}:
                                    our_targets = [p for p, state in self.obs['players'].items() if state['alive'] and self.relation(p) > 0]
                                    if not our_targets:
                                        continue
                                    victim = min(our_targets, key=lambda p: self.obs['players'][p]['hp'])
                                    amount = outcome['amount']
                                    risks.append({'skill_id': skill['skill_id'], 'timing': {'event': stage},
                                                  'condition': branch['condition'], 'response_required': '闪',
                                                  'victim': victim, 'amount': amount,
                                                  'points': self.damage(pid, victim, outcome.get('nature', 'NORMAL'), amount)[0],
                                                  'dying_exposure': self.obs['players'][victim]['hp'] <= amount,
                                                  'probability': None})
                                elif outcome['op'] == 'SOURCE_DISCARD_TWO_OR_DAMAGE':
                                    remaining = self.own['hand_count'] - sum(m.get('zone') == 'hand' for m in row['facts']['selected_cards'])
                                    hp_cost = self.hp_value(self.actor, 1)
                                    points = -min(2 if remaining >= 2 else hp_cost, hp_cost)
                                    risks.append({'skill_id': skill['skill_id'], 'timing': {'event': stage},
                                                  'condition': branch['condition'], 'victim': self.actor,
                                                  'points': points, 'dying_exposure': remaining < 2 and self.own['hp'] <= 1,
                                                  'probability': None})
        if risks:
            severe = [r for r in risks if r['dying_exposure']]
            penalty = min(r['points'] for r in (severe or risks))
            row['terms'].append({'kind': 'CONDITIONAL_COUNTER_RISK', 'points': penalty, 'risks': risks})
            row['risk_level'] = 'HIGH_RISK' if severe else 'CONDITIONAL_COUNTERATTACK'
            row['unknowns'].append('COUNTER_JUDGMENT_AND_REPLACEMENT_NO_PROBABILITY')

    def active_skill(self, row, action):
        model = skill_model(self.obs, action['parameters']['skill'])
        ir = (model or {}).get('executable_ir', {})
        effects = ir.get('effects', [])
        projection = SkillProjection(self.obs, self.actor, self.weights)
        projection.virtual_reward = self.virtual_reward
        facts = row['facts']
        if any(e['op'] == 'TRANSFER_SELECTED' for e in effects):
            projection.move(facts['selected_cards'], action['parameters']['target'], model['skill_id'])
            row['terms'].extend(projection.terms)
            row['skill_chain'].extend(projection.trace)
            row['unknowns'].extend(projection.unknowns)
        elif any(e['op'] == 'DISCARD_SELECTED' for e in ir.get('costs', [])):
            projection.move(facts['selected_cards'])
            row['terms'].extend(projection.terms)
            row['skill_chain'].extend(projection.trace)
            row['unknowns'].extend(projection.unknowns)
        if any(e['op'] == 'TARGET_SUIT_RANDOM_HAND' for e in effects):
            target = action['parameters']['target']
            transfer = self.relation(target) - 1
            hit = self.damage(self.actor, target)[0]
            row['status'] = 'ASSESSED'
            # The opponent chooses suit; no invented 75% success probability.
            row['terms'] = [{'kind': 'SUIT_GUESS_TRANSFER', 'points': transfer}]
            row['branches'] = [{'condition': 'SUIT_MATCH', 'points': transfer}, {'condition': 'SUIT_MISMATCH', 'points': transfer + hit}]
            row['unknowns'].append('OPPONENT_SUIT_CHOICE_AND_RANDOM_MATERIAL')
        elif any(e['op'] == 'SWAP_SEATS' for e in effects):
            a, b = action['parameters']['target']
            # Seat swaps retain identities; range changes are a conditional future asset.
            row['status'] = 'ASSESSED'
            row['terms'] = [{'kind': 'SEAT_SWAP_NO_IMMEDIATE_RESOURCE_GAIN', 'points': 0, 'players': [a, b]}]
            row['unknowns'].append('SEAT_SWAP_RANGE_AND_NEXT_TURN_PLANNING')


def extend_evaluation(observation, actions, rows, weights):
    context = Tactics(observation, actions, weights)
    for action, row in zip(actions, rows):
        context.enrich(row, action)
