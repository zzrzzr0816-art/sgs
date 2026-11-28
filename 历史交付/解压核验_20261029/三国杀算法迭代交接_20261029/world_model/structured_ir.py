"""Source-bound declarative rule models, distinct from installed game programs."""
from copy import deepcopy
from .core import UnsupportedRule
from .timing import validate_contract

SCHEMA = 'skill-rule-ir/1.0'
SCOPES = {'EVENT', 'CARD_USE', 'PHASE', 'TURN', 'ROUND', 'MATCH', 'STATE'}
DURATIONS = {'CURRENT_EVENT', 'CARD_USE_END', 'PHASE_END', 'TURN_END',
             'ROUND_END', 'MATCH_END', 'OWNER_NEXT_TURN_START',
             'TARGET_NEXT_TURN_START', 'TARGET_NEXT_DRAW_PHASE',
             'TARGET_NEXT_PLAY_PHASE', 'NEXT_MATCHING_EVENT', 'UNTIL_RECOVER',
             'UNTIL_DAMAGE', 'UNTIL_OWNER_DEATH', 'PERSISTENT'}


def ref(path):
    return {'ref': path}


def ex(op, *args):
    return {'op': op, 'args': list(args)}


def effect(op, **args):
    return {'op': op, **args}


def limit(count, scope='PHASE', key=None):
    return {'count': count, 'scope': scope, 'key': key or ['owner', 'skill_id'],
            'increment': 'ON_ACCEPTED_ACTIVATION'}


def branch(event, effects, *, condition=True, costs=(), choices=(), targets=(),
           limits=(), optional=True, duration='CURRENT_EVENT', phase=None,
           kind=None, **timing):
    node = {'event': event, **timing}
    if phase:
        node['phase'] = phase
    if event == 'PHASE_ACTIVE_WINDOW':
        node['phase'] = 'PLAY'
        condition = ex('AND', ex('OWNER_TURN'), ex('UNBLOCKED_PLAY_WINDOW'), condition)
    return {'activation_type': kind or ('ACTIVE' if event == 'PHASE_ACTIVE_WINDOW'
            else 'PASSIVE_MODIFIER' if event == 'RULE_QUERY'
            else 'TRIGGERED_OPTIONAL' if optional else 'TRIGGERED_MANDATORY'),
            'timing': [node], 'optional': optional, 'priority': 0,
            'conditions': condition, 'costs': list(costs), 'choices': list(choices),
            'targets': list(targets), 'effects': list(effects),
            'usage_limits': list(limits), 'duration': duration}


def validate_rule_ir(ir):
    if ir.get('schema_version') != SCHEMA or not ir.get('branches'):
        raise UnsupportedRule('Rule model requires a versioned, nonempty branch IR')
    if not ir.get('source_sha256') or not ir.get('skill_id'):
        raise UnsupportedRule('Rule model requires source binding and skill ID')
    required = {'branch_id', 'activation_type', 'timing', 'optional', 'priority',
                'conditions', 'costs', 'choices', 'targets', 'effects',
                'usage_limits', 'duration'}
    ids = set()
    for b in ir['branches']:
        if set(b) != required or b['branch_id'] in ids:
            raise UnsupportedRule('Incomplete or duplicate rule branch')
        ids.add(b['branch_id'])
        validate_contract(b)
        if not isinstance(b['optional'], bool) or not isinstance(b['priority'], int):
            raise UnsupportedRule('Invalid activation optionality or priority')
        if any(not isinstance(b[k], list) for k in ('costs', 'choices', 'targets', 'effects', 'usage_limits')):
            raise UnsupportedRule('Rule branch collections must be arrays')
        if not b['effects']:
            raise UnsupportedRule('Rule branch cannot have no effect')
        if b['duration'] not in DURATIONS:
            raise UnsupportedRule('Unknown rule duration')
        for quota in b['usage_limits']:
            if set(quota) != {'count', 'scope', 'key', 'increment'} or quota['scope'] not in SCOPES:
                raise UnsupportedRule('Invalid scoped usage quota')
            if not quota['key'] or quota['increment'] != 'ON_ACCEPTED_ACTIVATION':
                raise UnsupportedRule('Invalid quota identity or increment')
            if quota['count'] is not None and not isinstance(quota['count'], dict) and (
                    type(quota['count']) is not int or quota['count'] < 1):
                raise UnsupportedRule('Usage quota must be positive, symbolic or unlimited')
        choice_ids = set()
        for c in b['choices']:
            if not {'id', 'player', 'type', 'optional', 'selector'} <= c.keys():
                raise UnsupportedRule('Choice requires explicit owner and selector')
            if c['id'] in choice_ids:
                raise UnsupportedRule('Duplicate branch choice ID')
            choice_ids.add(c['id'])
            if c['type'] not in ('CARDS', 'PLAYERS', 'ENUM', 'ENUM_SET', 'INTEGER', 'ALLOCATION'):
                raise UnsupportedRule('Unknown choice kind')
    from .rule_ir_vocabulary import EXPRESSIONS, EFFECTS
    def walk(value):
        if isinstance(value, dict):
            if 'ref' in value and (set(value) != {'ref'} or not isinstance(value['ref'], str)):
                raise UnsupportedRule('Invalid IR reference')
            if 'op' in value:
                vocabulary = EXPRESSIONS if 'args' in value else EFFECTS
                if value['op'] not in vocabulary:
                    raise UnsupportedRule('Unknown rule IR operation: ' + value['op'])
                if 'args' in value and not isinstance(value['args'], list):
                    raise UnsupportedRule('Expression arguments must be an array')
                if value['op'] in ('SUBSCRIBE', 'DEFER'):
                    from .timing import canonical_timing
                    node = value.get('node')
                    if isinstance(node, str) and canonical_timing(node) != node:
                        raise UnsupportedRule('Continuation must use a canonical event ID')
                    if not isinstance(node, (dict, str)):
                        raise UnsupportedRule('Continuation requires a standard event reference')
                if value['op'] == 'TRANSFORM_CARD':
                    if not {'materials', 'outputs', 'attribute_policy', 'validation'} <= value.keys():
                        raise UnsupportedRule('Transformation requires explicit material, attributes and validation')
                if value['op'] == 'USE_CARD':
                    if not {'player', 'targets', 'virtual', 'validation'} <= value.keys():
                        raise UnsupportedRule('Card use requires explicit actor, targets and validation')
                if value['op'] == 'ZHULU':
                    if value.get('material') != {'owner': 'EACH_PARTICIPANT', 'zones': ['HAND'], 'count': 1}:
                        raise UnsupportedRule('Zhulu requires one hand card per participant')
                    if value.get('reveal') != 'SIMULTANEOUS' or value.get('winner') != 'UNIQUE_MAX_EFFECTIVE_RANK':
                        raise UnsupportedRule('Zhulu must reveal simultaneously and require a unique maximum')
                if value['op'] == 'STRONG_ATTACK':
                    deletion = value.get('delete_after_resolution', {})
                    if (value.get('order') != 'DECLARED_OPTION_ORDER' or deletion.get('count') != 1
                            or value.get('strong_id') not in deletion.get('exclude', [])):
                        raise UnsupportedRule('Strong attack requires ordered resolution and a non-strong deletion')
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
    walk(ir)
    return ir


def rule_card_needs(ir):
    """Infer auxiliary requirements from selections, queries and transformations."""
    entries = []
    def add(role, selector, path, **extra):
        entries.append({'role': role, 'selector': deepcopy(selector), 'ir_path': path, **extra})
    def actor_role(branch):
        def has(value, needle):
            return value == needle or (isinstance(value, dict) and any(has(v, needle) for v in value.values())) or (
                isinstance(value, list) and any(has(v, needle) for v in value))
        if has(branch['conditions'], ex('EQ', ref('event.source'), ref('owner'))):
            return 'SELF_SOURCE'
        if has(branch['conditions'], ex('EQ', ref('event.target'), ref('owner'))):
            return 'SELF_TARGET'
        return 'EVENT_DEFINED'
    def walk(node, path, branch):
        if isinstance(node, dict):
            op = node.get('op')
            if node.get('type') == 'CARDS' and 'selector' in node:
                selector = node['selector']
                add('MATERIAL_SELECTION' if selector.get('owner') == ref('owner')
                    else 'OTHER_PLAYER_SELECTION', selector, path,
                    resource_direction='SELECTOR_OWNER_DEFINED')
            if op == 'TRANSFORM_CARD':
                add('CONVERSION_MATERIAL', node['materials'], path,
                    outputs=deepcopy(node['outputs']), conditions=deepcopy(node.get('conditions', [])))
                if any(n in ('杀', '火杀', '雷杀') for n in node['outputs']):
                    add('EQUIPMENT_SYNERGY', {'names': ['诸葛连弩']}, path, mandatory=False,
                        conditions=['CAN_EQUIP', 'LEGAL_TARGET_AFTER_EQUIP',
                                    'SLASH_QUOTA_IS_BOTTLENECK', 'RECHECK_SKILL_MODIFIERS'])
            if op in ('CARD_IS', 'CARD_IN'):
                is_event = node['args'][0] == ex('EVENT_CARD')
                role = actor_role(branch) if is_event else 'QUERY_DEFINED'
                add('TRIGGER_CARD' if is_event else 'CARD_ATTRIBUTE_PRECONDITION',
                    {'subject': node['args'][0], 'predicate': deepcopy(node)}, path,
                    event_actor_role=role,
                    resource_direction='SELF_USE_OR_PLAY' if role == 'SELF_SOURCE'
                    else 'INCOMING_EVENT_CARD' if role == 'SELF_TARGET' else 'QUERY_DEFINED')
            if op == 'JUDGE':
                add('JUDGMENT_SUPPORT', {'predicate': deepcopy(node['condition'])}, path,
                    mandatory=False, requires='JUDGMENT_REPLACEMENT_PERMISSION')
            if op == 'FIND_GAIN':
                add('SKILL_PAYOFF_RESOURCE', node['selector'], path,
                    resource_direction='DECK_OR_DISCARD_GAIN_NOT_HAND_COST')
            if op == 'ZHULU':
                add('PINDIAN_MATERIAL', node['material'], path,
                    resource_direction='EACH_PARTICIPANT_SUBMITS_OWN_HAND_CARD',
                    conditions=['LEGAL_PINDIAN_PARTICIPANT', 'UNIQUE_MAX_EFFECTIVE_RANK_WINS'])
            if op == 'MODIFIER' and node.get('property') in (
                    'slash_response_count', 'slash_extra_target_count', 'slash_limit'):
                add('SKILL_PAYOFF_RESOURCE', {'names': ['杀', '火杀', '雷杀']}, path,
                    conditions=['LEGAL_SLASH_TARGET_EXISTS'])
            if op == 'MODIFIER' and node.get('property') == 'duel_response_count':
                add('SKILL_PAYOFF_RESOURCE', {'names': ['决斗']}, path)
            for k, v in node.items():
                walk(v, path + [k], branch)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, path + [i], branch)
    for i, b in enumerate(ir['branches']):
        walk(b, ['branches', i], b)
    return {'schema_version': 'card-needs/1.0',
            'semantics': 'DECISION_SUPPORT_NOT_LEGALITY_OR_GIFT_COMMAND', 'requirements': entries}


def compile_rule_character(source):
    """Compile authoring models without claiming unsupported game execution."""
    from .runtime_compiler import digest
    skills = []
    for s in source['skills']:
        ir = validate_rule_ir(s['rule_ir'])
        if ir['skill_id'] != s['skill_id'] or s['rule_ir_sha256'] != digest(ir):
            raise UnsupportedRule('Rule IR binding changed')
        skills.append({'skill_id': s['skill_id'], 'name': s['name'],
                       'modeling_status': 'STRUCTURED_WITH_RULE_GAPS' if ir['rule_dependencies'] else 'STRUCTURED',
                       'rule_ir': deepcopy(ir), 'card_needs': rule_card_needs(ir)})
    return {'schema_version': 'structured-character-rules/1.0',
            'template_id': source['template_id'], 'general_id': source['general_id'],
            'base_state': deepcopy(source['base_state']),
            'mechanism_contracts': deepcopy(source.get('mechanism_contracts', {})),
            'modeling_status': 'STRUCTURED_WITH_RULE_GAPS' if any(s['rule_ir']['rule_dependencies'] for s in skills) else 'STRUCTURED',
            'execution_status': 'NOT_INSTALLED', 'game_runtime_compatible': False,
            'runtime_requirements': ['RULE_IR_INTERPRETER', 'EVENT_CONTINUATIONS',
                                     'SCOPED_HISTORY_AND_CHOICES'], 'skills': skills}
