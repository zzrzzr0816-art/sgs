"""Bounded, observation-only value projection for structured skill listeners.

This is a strategy account, not an alternate legal-action generator. Unknown
expressions/effects are retained as IR references, never treated as true.
"""
from copy import deepcopy

UNKNOWN = object()


def annotate_coverage(rows):
    """Base-effect assessment and full skill-chain projection are separate gates."""
    prefixes = ('SKILL_EFFECT:', 'SKILL_CHOICE_OR_CONDITION:', 'SKILL_IF:', 'SKILL_REPEAT:',
                'SKILL_COUNTER:', 'SKILL_DRAW:', 'SKILL_MODIFIER:', 'VIRTUAL_REWARD:',
                'JUDGMENT_BRANCH_EFFECT:', 'JUDGMENT_PURPOSE_NOT_PROJECTED',
                'SKILL_CHAIN_BUDGET_EXCEEDED', 'SEAT_SWAP_RANGE_AND_NEXT_TURN_PLANNING')
    for row in rows:
        row['unprojected_skill_nodes'] = [u for u in row['unknowns'] if u.startswith(prefixes)]
        row['skill_chain_projection_complete'] = row['status'] == 'ASSESSED' and not row['unprojected_skill_nodes']
    return all(r['skill_chain_projection_complete'] for r in rows)


def skills(observation, pid):
    player = observation['players'][pid]
    model = observation.get('character_models', {}).get(player['template_id'], {})
    enabled = {s['skill_id'] for s in player.get('skills', [])} - set(player.get('disabled_skills', []))
    return [s for s in model.get('skills', []) if s['skill_id'] in enabled]


def query(observation, pid, prop, default):
    value = default
    has_weapon = any(c['category'] == '武器' for c in observation['players'][pid]['equipment'])
    for skill in skills(observation, pid):
        for entry in skill.get('executable_ir', {}).get('queries', []):
            if entry['property'] != prop or entry.get('if_no_weapon') and has_weapon or entry.get('when'):
                continue
            value = value + entry['value'] if entry.get('operation') == 'ADD' and value is not None else entry['value']
    return value


class SkillProjection:
    def __init__(self, observation, actor, weights):
        self.obs = deepcopy(observation)
        self.actor = actor
        self.weights = weights
        self.terms = []
        self.trace = []
        self.unknowns = []
        self.nodes = 0
        self.max_nodes = 64
        self.counters = {tuple(row['key']): row['value'] for row in observation.get('usage_counters', [])}
        self.virtual_reward = None

    def relation(self, pid):
        return 1 if self.obs['players'][pid]['team'] == self.obs['players'][self.actor]['team'] else -1

    def add(self, kind, points, **data):
        self.terms.append({'kind': kind, 'points': points, **data})

    def value(self, expr, ctx):
        if not isinstance(expr, dict):
            return expr
        if 'ref' in expr:
            node = ctx
            for part in expr['ref'].split('.'):
                if not isinstance(node, dict) or part not in node:
                    return UNKNOWN
                node = node[part]
            return node
        op = expr.get('op')
        args = [self.value(v, ctx) for v in expr.get('args', [])]
        if op == 'AND':
            return False if any(v is False for v in args) else UNKNOWN if any(v is UNKNOWN for v in args) else all(args)
        if any(v is UNKNOWN for v in args):
            return UNKNOWN
        if op in ('EQ', 'NE', 'GE', 'GT', 'IN', 'NOT_IN', 'MUL'):
            try:
                return {'EQ': lambda: args[0] == args[1], 'NE': lambda: args[0] != args[1],
                        'GE': lambda: args[0] >= args[1], 'GT': lambda: args[0] > args[1],
                        'IN': lambda: args[0] in args[1], 'NOT_IN': lambda: args[0] not in args[1],
                        'MUL': lambda: args[0] * args[1]}[op]()
            except (TypeError, IndexError):
                return UNKNOWN
        pid = args[0] if args else None
        player = self.obs['players'].get(pid) if isinstance(pid,str) else None
        if op == 'SELECTED_COUNT':
            return len(ctx['args'].get('cards', []))
        if op in ('LOST_HAND_COUNT', 'LOST_EQUIPMENT_COUNT'):
            return ctx['event']['payload'].get(op, {}).get(pid, 0)
        if op == 'HAND_COUNT' and player:
            return player['hand_count']
        if op == 'RESOURCE' and player:
            return player.get('marks', {}).get(args[1], 0)
        if op == 'OWN_CARD_COUNT' and player:
            return player['hand_count'] + len(player['equipment'])
        if op == 'HP' and player:
            return player['hp']
        if op == 'LIVING':
            return bool(player and player['alive'])
        if op == 'ANY_WOUNDED_LIVING':
            return any(p['alive'] and p['hp'] < p['max_hp'] for p in self.obs['players'].values())
        if op == 'UNIQUE_MAX_HP' and player:
            return all(p['hp'] < player['hp'] for other, p in self.obs['players'].items() if other != pid and p['alive'])
        if op == 'HEART_HAND_COUNT' and player and 'hand' in player:
            return sum(c.get('effective', c).get('suit') == 'heart' for c in player['hand'])
        if op == 'IN_ATTACK_RANGE':
            return self.obs['distances'].get(args[0], {}).get(args[1], 99) <= self.obs['players'][args[0]]['rules']['attack_range']
        if op == 'DAMAGE_CARD_NAME':
            return ctx['event']['payload'].get('card_view', {}).get('name', UNKNOWN)
        if op == 'OWNER_USED_DAMAGE_CARD':
            return ctx['event'].get('source') == ctx['owner'] and ctx['event']['payload'].get('card_use', False)
        return UNKNOWN

    def context(self, owner, sid, event, args=None):
        return {'owner': owner, 'skill_id': sid, 'event': event, 'args': args or {},
                'world': {'turn_state': self.obs['turn'], 'phase_state': self.obs['phase']}}

    def emit(self, stage, event):
        if self.nodes >= self.max_nodes:
            self.unknowns.append('SKILL_CHAIN_BUDGET_EXCEEDED')
            return
        self.nodes += 1
        for pid, player in self.obs['players'].items():
            if not player['alive'] or player['hp'] <= 0:
                continue  # Do not borrow post-damage income before surviving dying/rescue.
            for skill in skills(self.obs, pid):
                ir = skill.get('executable_ir', {})
                hooks = [([], ir)] if 'stage' in ir else []
                hooks += [(['listeners', i], hook) for i, hook in enumerate(ir.get('listeners', []))]
                for path, hook in hooks:
                    if hook['stage'] != stage:
                        continue
                    ctx = self.context(pid, skill['skill_id'], event)
                    condition = self.value(hook['when'], ctx)
                    if condition is False:
                        continue
                    item = {'skill_id': skill['skill_id'], 'owner': pid, 'ir_path': path,
                            'timing': {'event': stage}, 'condition': None if condition is UNKNOWN else bool(condition),
                            'effect_ops': [e['op'] for e in hook['effects']], 'optional': hook.get('optional', False)}
                    self.trace.append(item)
                    if condition is UNKNOWN or hook.get('choice_cards') or hook.get('choice_target') or hook.get('choice_player'):
                        self.unknowns.append('SKILL_CHOICE_OR_CONDITION:' + skill['skill_id'])
                        continue
                    count = self.value(hook.get('repeat', 1), ctx)
                    if not isinstance(count, int) or not 0 <= count <= 16:
                        self.unknowns.append('SKILL_REPEAT:' + skill['skill_id'])
                        continue
                    # Supported optional production is beneficial to its owner. Other
                    # optional branches stay explicit until there is a canonical choice.
                    for _ in range(count):
                        self.effects(hook['effects'], ctx, path + ['effects'])

    def move(self, selected, destination=None, skill_id=None):
        lost_hand = {}; lost_equipment = {}
        for material in selected:
            owner = material.get('owner')
            if owner not in self.obs['players']:
                self.unknowns.append('HIDDEN_MATERIAL')
                continue
            p = self.obs['players'][owner]
            if material['zone'] == 'hand':
                p['hand_count'] -= 1
                lost_hand[owner] = lost_hand.get(owner, 0) + 1
            elif material['zone'] == 'equipment':
                lost_equipment[owner] = lost_equipment.get(owner, 0) + 1
            zone = material['zone']
            if zone in ('hand', 'equipment'):
                for index, card in enumerate(p.get(zone, [])):
                    if card.get('effective', card) == material.get('card'):
                        p[zone].pop(index)
                        break
            if destination:
                self.obs['players'][destination]['hand_count'] += 1
        self.emit('AFTER_CARD_MOVE', {'source': self.actor, 'target': destination, 'skill': skill_id,
                  'payload': {'LOST_HAND_COUNT': lost_hand, 'LOST_EQUIPMENT_COUNT': lost_equipment}})

    def effects(self, effects, ctx, path):
        for index, effect in enumerate(effects):
            if self.nodes >= self.max_nodes:
                self.unknowns.append('SKILL_CHAIN_BUDGET_EXCEEDED')
                return
            self.nodes += 1
            op = effect['op']; owner = ctx['owner']; sid = ctx['skill_id']
            val = lambda field: self.value(effect[field], ctx)
            detail = {'skill_id': sid, 'ir_path': path + [index]}
            if op == 'DRAW':
                pid, count = val('player'), val('count')
                if pid not in self.obs['players'] or not isinstance(count, int):
                    self.unknowns.append('SKILL_DRAW:' + sid); continue
                self.add('SKILL_CHAIN_DRAW', self.relation(pid) * count * self.weights['draw'], **detail)
                self.obs['players'][pid]['hand_count'] += count
                self.unknowns.append('DRAW_IDENTITIES')
            elif op == 'IF':
                condition = self.value(effect['condition'], ctx)
                if condition is UNKNOWN:
                    self.unknowns.append('SKILL_IF:' + sid)
                else:
                    branch = 'then' if condition else 'else'
                    self.effects(effect.get(branch, []), ctx, path + [index, branch])
            elif op == 'COUNTER_ADD':
                count = val('value')
                if not isinstance(count, int):
                    self.unknowns.append('SKILL_COUNTER:' + sid); continue
                key = (owner, sid, effect['counter'].lower(), self.obs['phase']['number'])
                old = self.counters.get(key, 0); self.counters[key] = old + count
                self.emit('COUNTER_CHANGED', {'source': owner, 'target': None, 'skill': sid,
                          'payload': {'counter': effect['counter'], 'old': old, 'new': old + count}})
            elif op == 'OPEN_VIRTUAL_CARD_CHOICE':
                if self.virtual_reward:
                    points, reward = self.virtual_reward(owner, effect['allowed_names'], self.obs)
                    self.add('CONDITIONAL_VIRTUAL_REWARD', points, choices=reward, **detail)
                    self.unknowns.append('VIRTUAL_REWARD_REVALIDATE_AFTER_TRANSFER')
                else:
                    self.unknowns.append('VIRTUAL_REWARD:' + sid)
            elif op == 'MODIFIER':
                pid = val('player')
                if effect['property'] == 'hand_limit' and effect['operation'] == 'ADD' and pid in self.obs['players']:
                    self.obs['players'][pid]['rules']['hand_limit'] += val('value')
                else:
                    self.unknowns.append('SKILL_MODIFIER:' + sid)
            elif op == 'TARGET_FLAG':
                ctx['event']['payload'][effect['field']] = val('value')
            elif op == 'EVENT_ADD':
                field = effect['field']
                ctx['event']['payload'][field] = ctx['event']['payload'].get(field, 0) + val('value')
            elif op == 'ALLOCATE_TOP':
                count = effect['count']
                self.add('CONDITIONAL_TEAM_ALLOCATION', self.relation(owner) * count * self.weights['draw'], **detail)
                self.unknowns.append('ALLOCATION_REQUIRES_CHOICE_AND_SURVIVAL')
            else:
                self.unknowns.append('SKILL_EFFECT:' + sid + ':' + op)

    def project_card_use(self, action, facts):
        self.move(facts['selected_cards'])
        view = {'name': facts['selected_name'], 'category': None, 'color': None}
        if facts['selected_cards']:
            view.update(facts['selected_cards'][0].get('card', {}))
            view['name'] = facts['selected_name']
        from world_model.card_models import rule_for
        if facts['selected_name']:
            view['category'] = rule_for(facts['selected_name'])['category']
        colors = {m.get('card', {}).get('color') for m in facts['selected_cards']}
        view['color'] = next(iter(colors)) if len(colors) == 1 else None
        self.emit('CARD_USING', {'source': self.actor, 'target': None, 'skill': action['parameters'].get('skill'),
                  'payload': {'name': facts['selected_name'], 'card_view': view}})
        return self
