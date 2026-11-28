"""Explicit Ji/Zhi character authoring data. Never infer effects from prose."""
from world_model.structured_ir import branch as B, effect as F, ex as X, ref as R, limit as L

O = R('owner')
S = R('event.source')
T = R('event.target')
C = X('EVENT_CARD')
SLASH = ['杀', '火杀', '雷杀']
OWN = X('EQ', S, O)
HIT = X('EQ', T, O)
ME = X('OWNER_TURN')
PLAY = X('PHASE_IS', 'PLAY')
NORMAL_USE = ['NORMAL_TIMING', 'NORMAL_TARGETS', 'NORMAL_DISTANCE', 'NORMAL_QUOTA']
GRANTED_USE = ['SKILL_GRANTED_USE_WINDOW', 'NORMAL_TARGETS', 'NORMAL_DISTANCE', 'NORMAL_QUOTA']


def choice(name, kind, selector, player=O, optional=False, **extra):
    return {'id': name, 'player': player, 'type': kind, 'optional': optional,
            'selector': selector, **extra}


def target(name='target', other=False, min=1, max=1, **extra):
    return choice(name, 'PLAYERS', {'living': True, 'exclude': [O] if other else [],
                                  'min': min, 'max': max, **extra})


def cards(name='cards', owner=O, zones=None, min=1, max=1, **extra):
    return choice(name, 'CARDS', {'owner': owner, 'zones': zones or ['HAND', 'EQUIPMENT'],
                                'min': min, 'max': max, 'attributes': 'EFFECTIVE', **extra})


def enum(name, values, player=O, **extra):
    return choice(name, 'ENUM', {'values': values}, player, **extra)


def use(name, player=O, targets=R('choice.target'), **extra):
    args = {'player': player, 'name': name, 'targets': targets, 'virtual': True,
            'validation': GRANTED_USE, **extra}
    return F('USE_CARD', **args)


def draw(n=1, player=O):
    return F('DRAW', player=player, count=n, endpoint='TOP')


def discard(selected=R('choice.cards'), actor=O):
    return F('DISCARD', cards=selected, actor=actor, destination='DISCARD_PILE')


def move(selected, to, player=O, **extra):
    return F('MOVE_CARDS', cards=selected, zone=to, owner=player, **extra)


def state(name, value, scope='MATCH', **extra):
    return F('SET_STATE', name=name, value=value, scope=scope, **extra)


def st(name):
    return X('STATE', O, name)


def if_(condition, yes, no=()):
    return F('IF', condition=condition, then=list(yes), otherwise=list(no))


def damage(target_, amount=1, source=O, nature='NORMAL'):
    return F('DAMAGE', source=source, target=target_, amount=amount, nature=nature)


def gain(selector, n=1, player=O, zones=None, random=False, result='gained'):
    return F('FIND_GAIN', player=player, zones=zones or ['DRAW_PILE'], selector=selector,
             count=n, selection='UNIFORM_RANDOM' if random else 'RULE_CHOICE_UNRESOLVED',
             on_shortage='GAIN_AVAILABLE', result=result)


def modifier(prop, value, player=O, expires='TURN_END', operation='ADD', **extra):
    return F('MODIFIER', property=prop, operation=operation, value=value,
             player=player, expires=expires, **extra)


def active(effects, **kw):
    return B('PHASE_ACTIVE_WINDOW', effects, **kw)


def hook(event, effects, condition=OWN, **kw):
    return B(event, effects, condition=condition, **kw)


def query(prop, value, **kw):
    return B('RULE_QUERY', [modifier(prop, value, expires='PERSISTENT', **kw)],
             optional=False, duration='PERSISTENT', property=prop)


def spec(*branches, states=None, dependencies=()):
    for i, b in enumerate(branches):
        b['branch_id'] = f'B{i:02d}'
    return {'branches': list(branches), 'state': states or {},
            'rule_dependencies': list(dependencies)}


def rhythm(branches, turn_condition, skill, event='CARD_USING'):
    return spec(*branches,
        hook(event, [F('SWITCH_STATE', name='rhythm', states=['PING', 'ZE']),
                             F('RESET_QUOTA', skill=skill, scope='CURRENT_LIMIT_SCOPE')],
             condition=X('AND', PLAY, turn_condition), optional=False),
        states={'rhythm': {'initial': 'PING', 'scope': 'MATCH'}})


RULES = {}

# Talent: state switches retain both branches and reset their scoped quotas.
RULES['极大乔'] = {
 '节烈': spec(active([
    F('CHOOSE', id='mode', cases={
      'USE': [F('DEFER', node='CARD_USE_END', child=use(R('choice.card_name'),
                   player=R('choice.target'), targets=R('choice.card_targets'), physical=True,
                   virtual=False, materials=R('choice.target_card')),
                   effects=[if_(X('AND', X('CARD_IN', R('child.card'), SLASH),
                       X('EQ', X('CARD_PROPERTY', R('child.card'), 'color'), 'red')),
                       [F('LOSE_HP', target=O, amount=1), F('REFUND_QUOTA', skill='节烈', scope='PHASE')])])],
      'COPY_NEXT': [state('xiangzhi_copy_target', R('choice.target'))]}),
    F('SWITCH_STATE', skill='相知', name='rhythm', states=['PING', 'ZE']),
    F('RESET_QUOTA', skill='相知', scope='PHASE')],
    choices=[target(other=True), enum('mode', ['USE', 'COPY_NEXT'])], limits=[L(1)])),
 '相知': spec(active([
    if_(X('EQ', st('rhythm'), 'PING'), [draw()], [F('RECOVER', target=O, amount=1)]),
    if_(X('PLAYER_ALIVE', st('xiangzhi_copy_target')),
        [if_(X('EQ', st('rhythm'), 'PING'), [draw(1, st('xiangzhi_copy_target'))],
            [F('RECOVER', target=st('xiangzhi_copy_target'), amount=1)]),
         state('xiangzhi_copy_target', None)])], limits=[L(1)]),
    states={'rhythm': {'initial': 'PING', 'scope': 'MATCH'},
            'xiangzhi_copy_target': {'initial': None, 'scope': 'MATCH'}}),
}
RULES['极小乔'] = {
 '同心': rhythm([active([F('CHOOSE', id='rhythm', value=st('rhythm'), cases={
    'PING': [F('SELECT_CARDS', choice=cards('given', owner=R('choice.target'), zones=['HAND']),
               player=R('choice.target')), move(R('choice.given'), 'HAND'),
             if_(X('LE', X('HAND_COUNT', R('choice.target')), X('HAND_COUNT', O)),
                 [draw(1, R('choice.target'))])],
    'ZE': [F('SELECT_CARDS', choice=cards('given', zones=['HAND']), player=O),
           move(R('choice.given'), 'HAND', R('choice.target')),
           if_(X('GE', X('HAND_COUNT', R('choice.target')), X('HAND_COUNT', O)),
               [damage(R('choice.target'))])]})],
    choices=[target(other=True)], limits=[L(1)])],
    X('AND', OWN, X('NOT_IN', X('CARD_PROPERTY', C, 'category'),
       X('USED_CATEGORIES', O, 'TURN', 'BEFORE_CURRENT_CARD'))), '同心'),
 '韶颜': spec(hook('AFTER_BECOME_TARGET', [draw()],
    condition=X('AND', HIT, X('NE', S, O), X('GT', X('HAND_COUNT', S), X('HAND_COUNT', O))),
    limits=[L(1, 'TURN')])),
}
RULES['极蔡文姬'] = {
 '悲笳': rhythm([B('PHASE_ACTIVE_WINDOW', [F('TRANSFORM_CARD', materials={'owner': O,
    'zones': ['HAND', 'EQUIPMENT'], 'count': 1, 'rank_condition': X('GT', R('material.rank'),
        X('CARD_PROPERTY', X('LAST_CARD', O, 'MATCH'), 'rank'))},
    outputs=['NORMAL_TRICK'], output_name=R('choice.name'),
    attribute_policy={'suit': 'NONE', 'rank': 'UNRESOLVED', 'color': 'MATERIAL_AGREEMENT'},
    validation=NORMAL_USE, targets=R('choice.targets'))], condition=X('EQ', st('rhythm'), 'PING'),
    kind='TRANSFORMATION', choices=[enum('name', X('AVAILABLE_NAMES', 'NORMAL_TRICK'))], limits=[L(1, 'TURN')]),
    B('PHASE_ACTIVE_WINDOW', [F('TRANSFORM_CARD', materials={'owner': O,
    'zones': ['HAND', 'EQUIPMENT'], 'count': 1, 'rank_condition': X('LT', R('material.rank'),
        X('CARD_PROPERTY', X('LAST_CARD', O, 'MATCH'), 'rank'))},
    outputs=['BASIC'], output_name=R('choice.name'),
    attribute_policy={'suit': 'NONE', 'rank': 'UNRESOLVED', 'color': 'MATERIAL_AGREEMENT'},
    validation=NORMAL_USE, targets=R('choice.targets'))], condition=X('EQ', st('rhythm'), 'ZE'),
    kind='TRANSFORMATION', choices=[enum('name', X('AVAILABLE_NAMES', 'BASIC'))], limits=[L(1, 'TURN')])],
    X('AND', OWN, X('EQ', X('CARD_PROPERTY', C, 'rank'),
      X('CARD_PROPERTY', X('LAST_CARD', O, 'MATCH', 'BEFORE_CURRENT_CARD'), 'rank'))), '悲笳'),
 '思赋': spec(active([gain({'rank': R('choice.rank')}, random=True)],
    choices=[enum('mode', ['USED', 'UNUSED']), choice('rank', 'INTEGER',
        {'min': 1, 'max': 13, 'condition': X('EQ',
            X('IN', R('choice.rank'), X('USED_RANKS', O, 'TURN')), X('EQ', R('choice.mode'), 'USED'))})],
    limits=[L(1, 'PHASE', ['owner', 'skill_id', 'choice.mode'])])),
}
RULES['极貂蝉'] = {
 '箫韶': rhythm([active([F('CHOOSE', id='rhythm', value=st('rhythm'), cases={
    'PING': [F('SELECT_CARDS', choice=cards(owner=R('choice.target')), player=O), discard(),
       use('杀', player=R('choice.target'), targets=R('choice.slash_targets'),
           overrides={'distance_unlimited': True, 'quota_unlimited': True, 'counts_quota': False,
             'extra_target_choice': {'player': O, 'condition': X('IN', O, R('choice.slash_targets')),
                                     'max': 1, 'optional': True}})],
    'ZE': [draw(1, R('choice.target')), modifier('nullify_next_card', True,
           player=R('choice.target'), expires='TURN_END', consume='NEXT_CARD_USE')]})],
    choices=[target()], limits=[L(1)])], X('CARD_IS', C, '酒'), '箫韶', event='CARD_USE_END'),
 '献觞': spec(active([draw(), use('酒', player=R('choice.target'), targets=[R('choice.target')])],
    condition=X('EQ', X('COUNT', X('WINE_PLAYERS')), 0),
    choices=[target(), cards(min=X('COUNTER', O, '献觞', 'PHASE'),
                               max=X('COUNTER', O, '献觞', 'PHASE'))], costs=[discard()],
    limits=[L(None)], duration='CURRENT_EVENT')),
 '嫩妍': spec(hook('PHASE_START_FINISH', [draw()],
    condition=X('GT', X('COUNT', X('LOST_CARDS', O, 'TURN')), 0), optional=False)),
}
RULES['极张春华'] = {
 '绝决': spec(hook('TURN_END', [F('LOSE_HP', target=R('choice.target'), amount=1)],
    condition=X('HISTORY', 'EMPTY_HAND_AFTER_LOSS', O, 'TURN'), optional=False,
    choices=[target()])),
 '情逝': spec(hook('TARGET_SELECTED', [
    F('LET', name='x', value=X('MAX', 1, X('LOST_HP', O))),
    F('LET', name='other', value=X('SELECT', [S, T], {'exclude': O, 'count': 1})),
    F('SELECT_CARDS', choice=cards('self_cards', min=X('MIN', R('local.x'),
        X('COUNT', X('PLAYER_CARDS', O, ['HAND', 'EQUIPMENT']))), max=R('local.x')), player=O),
    F('SELECT_CARDS', choice=cards('other_cards', owner=R('local.other'),
        min=X('MIN', R('local.x'), X('COUNT', X('PLAYER_CARDS', R('local.other'), ['HAND', 'EQUIPMENT']))),
        max=R('local.x')), player=O), discard(R('choice.self_cards')), discard(R('choice.other_cards')),
    F('SUBSCRIBE', node='AFTER_DAMAGE', key=R('event.payload.card_use'),
        condition=X('AND', X('EQ', R('event.payload.card_use'), R('subscription.card_use')),
                    X('FIRST_EVENT', 'DAMAGE_BY_CARD_USE', R('subscription.card_use'))),
        effects=[draw(R('local.x'))], expires='CARD_USE_END')],
    condition=X('AND', X('EQ', X('TARGET_COUNT'), 1),
        X('OR', X('AND', OWN, X('NE', T, O)), X('AND', HIT, X('NE', S, O)))),
    limits=[L(2, 'TURN')]), dependencies=['QINGSHI_MULTI_DAMAGE_DRAW_COUNT_NOT_SPECIFIED']),
 '清绝': spec(hook('DYING_ENTER', [F('RECOVER_TO', target=O, hp=1),
    F('SKIP_PHASE', player=O, phase='DRAW', occurrence='NEXT')], condition=HIT,
    limits=[L(1, 'MATCH')], kind='LIMITED')),
}
RULES['极曹植'] = {
 '才溢': spec(hook('AFTER_CARD_MOVE', [
    F('LET', name='x', value=X('ADD', X('CLASS_COUNT', X('PLAYER_CARDS', O, ['HAND'])),
        X('MIN', 3, X('COUNTER', O, '才溢', 'MATCH', 'INCLUDING_CURRENT_ACTIVATION')))),
    F('REVEAL', cards=X('TOP_CARDS', R('local.x')), result='revealed'),
    F('CHOOSE', id='color', cases={c: [move(X('SELECT', R('local.revealed'),
        {'color': c}), 'HAND')] for c in ('red', 'black')}),
    move(X('OBTAINABLE', R('local.revealed'), ['PROCESSING']), 'DISCARD_PILE', None)],
    condition=X('AND', X('EQ', X('EVENT_REASON'), 'use'),
        X('HISTORY', 'LAST_HAND_CATEGORY_LOST_BY_THIS_MOVE', O, 'EVENT')),
    choices=[enum('color', ['red', 'black'])], limits=[L(1, 'TURN')])),
 '遨想': spec(B('PHASE_ACTIVE_WINDOW', [use('酒', targets=[O]),
    gain({'category_not_in': X('CARD_PROPERTY', X('PLAYER_CARDS', O, ['HAND']), 'category')}, random=True),
    F('SUBSCRIBE', node='TURN_END', effects=[F('CHOOSE', id='penalty',
        player=O, cases={'TURN_OVER': [F('TURN_OVER', player=O, to='BACK', only_if='FACE_UP')],
        'DISABLE': [F('DISABLE_SKILL', player=O, skill='才溢', expires='ROUND_END')]},
        unavailable={'TURN_OVER': X('STATE_IS', O, 'face_up', False)})],
        expires='TURN_END', consume='ONCE')], limits=[L(1, 'TURN')])),
}
RULES['极甄姬'] = {
 '思怨': spec(hook('AFTER_DAMAGE', [F('RECORD_DAMAGE_HISTORY', source=S,
    target=R('choice.target'), amount=1, hp_change=False, emit_damage_event=False),
    draw(), draw(1, R('choice.target'))], condition=HIT, choices=[target(other=True)])),
 '神赋': spec(hook('AFTER_DAMAGE', [F('ADD_MARK', player=O, mark='洛神', value=1, max=6)],
    condition=X('EQ', X('EVENT_DAMAGE'), 1), optional=False),
    hook('PHASE_START_FINISH', [F('LET', name='x', value=X('MARK', O, '洛神')),
    F('SET_MARK', player=O, mark='洛神', value=0),
    F('REVEAL', cards=X('TOP_CARDS', R('local.x')), result='revealed'),
    F('CHOOSE', id='mode', cases={
      'BLACK_USE': [F('FOR_EACH', collection=X('SELECT', R('local.revealed'), {'color': 'black'}),
          order='OWNER_CHOICE', effects=[F('USE_CARD', player=O, cards=[R('item')], virtual=False,
              targets=R('choice.targets'), optional=True, validation=GRANTED_USE)])],
      'RED_GAIN': [move(X('SELECT', R('local.revealed'), {'color': 'red'}), 'HAND')]}),
    move(X('OBTAINABLE', R('local.revealed'), ['PROCESSING']), 'DISCARD_PILE', None)],
    choices=[enum('mode', ['BLACK_USE', 'RED_GAIN'])], optional=False)),
}
RULES['极辛宪英'] = {
 '言正': spec(hook('DRAW_MODIFY', [F('REPLACE_PHASE_DRAW', player=O, draws=[
    {'player': O, 'count': 3}, {'player': R('choice.target'), 'count': 3}]),
    F('SUBSCRIBE', node='AFTER_DAMAGE_CAUSED',
      condition=X('IN', S, [O, R('choice.target')]), consume='FIRST_MATCHING_EVENT',
      effects=[F('SELECT_CARDS', choice=cards(owner=S), player=O), discard()],
      expires='OWNER_NEXT_TURN_START')],
    condition=X('AND', HIT, X('EQ', X('EVENT_REASON'), 'phase_draw')), choices=[target(other=True)],
    duration='OWNER_NEXT_TURN_START')),
 '高节': spec(hook('PHASE_START_PLAY', [F('LET', name='low', value=X('MIN_RANK',
    X('PLAYER_CARDS', O, ['HAND', 'EQUIPMENT', 'JUDGE']))),
    F('LET', name='high', value=X('MAX_RANK', X('PLAYER_CARDS', O, ['HAND', 'EQUIPMENT', 'JUDGE']))),
    F('RECAST', cards=R('choice.extrema'), one_physical_card_once=True),
    F('CHOOSE', id='benefit', cases={'DRAW': [draw(2, R('choice.target'))],
       'RECOVER': [F('RECOVER', target=R('choice.target'), amount=1)]}),
    modifier('card_target_prohibited', True, operation='SET',
      predicate=X('AND', X('LT', X('HP', R('query.target')), X('HP', O)),
      X('GE', R('query.card.rank'), R('local.low')), X('LE', R('query.card.rank'), R('local.high'))))],
    choices=[cards('extrema', zones=['HAND', 'EQUIPMENT', 'JUDGE'], min=1, max=2,
        ranks='ONE_MIN_AND_ONE_MAX_DISTINCT_UIDS'), target(), enum('benefit', ['DRAW', 'RECOVER'])]),
    dependencies=['GAOJIE_COINCIDENT_MIN_MAX_CARD_SELECTION_NOT_SPECIFIED']),
}
RULES['极孔融'] = {
 '讥谏': spec(hook('PHASE_END_PLAY', [F('ANNOTATE_CARD', cards=R('choice.marked'),
      tag='讥谏', visibility=[O], duration='NEXT_MATCHING_EVENT'),
    F('SUBSCRIBE', node='AFTER_CARD_MOVE', condition=X('AND', X('NOT', ME),
      X('IN', R('choice.marked'), X('GAINED_CARDS', None, 'DISCARD_PILE'))),
      effects=[F('SELECT_CARDS', choice=target('victim', other=True), player=O),
          damage(R('choice.victim'))], optional=True,
      expires='NEXT_MATCHING_EVENT', consume='ON_ACCEPTED_ACTIVATION')],
    choices=[cards('marked', owner=None, zones=['HAND', 'EQUIPMENT', 'JUDGE', 'DRAW_PILE',
       'DISCARD_PILE'], categories=['基本牌', '锦囊牌'], selection_visibility='SECRET')]),
    dependencies=['JIJIAN_MARKABLE_CARD_ZONE_NOT_SPECIFIED']),
 '诤仁': spec(hook('TURN_END', [F('CHOOSE', id='mode', player=O, cases={
    'GIVE': [F('SELECT_CARDS', choice=cards(owner=X('TURN_ACTOR'), min=2, max=2),
        player=X('TURN_ACTOR')), move(R('choice.cards'), 'HAND', R('choice.target'))],
    'DISCARD_DRAW': [F('SELECT_CARDS', choice=cards(owner=X('TURN_ACTOR'), min=2, max=2),
        player=X('TURN_ACTOR')), discard(actor=X('TURN_ACTOR')), draw(2, R('choice.target'))],
    'SWAP_SUITS': [F('SWAP_CARDS', a=X('SELECT', X('PLAYER_CARDS', X('TURN_ACTOR'), ['HAND']),
        {'suit': X('SUIT_MAJORITY', X('TURN_ACTOR'))}),
        b=X('SELECT', X('PLAYER_CARDS', R('choice.target'), ['HAND']),
        {'suit': X('SUIT_MINORITY', R('choice.target'))}), simultaneous=True)]})],
    condition=X('GT', X('HISTORY', 'ACTUAL_DAMAGE_COUNT', 'ALL', 'TURN'), 0),
    choices=[target(exclude=[X('TURN_ACTOR')]), enum('mode', ['GIVE', 'DISCARD_DRAW', 'SWAP_SUITS'],
        exclude=X('HISTORY', '诤仁_OPTIONS', O, 'ROUND'))],
    limits=[L(1, 'ROUND', ['skill_id', 'choice.mode'])]),
    dependencies=['ZHENGREN_TIED_SUIT_SELECTION_NOT_SPECIFIED']),
}
RULES['极黄月英'] = {
 '妙笔': spec(hook('CARD_USE_END', [move(X('OBTAINABLE', X('CARD_SUBCARDS', C)),
     'SPECIAL_ZONE', R('choice.target'), special='妙笔', face_up=True)],
    condition=X('AND', OWN, PLAY, X('CARD_IN', C, ['TRICK'])),
    choices=[target(allowed=X('CARD_TARGETS', C))],
    limits=[L(1, 'TURN', ['owner', 'skill_id', 'event.card.name'])]),
    hook('PHASE_START_PREPARE', [F('CHOOSE', id='mode', player=S, cases={
      'GIVE_TRICK': [F('SELECT_CARDS', choice=cards(owner=S, categories=['锦囊牌']), player=S),
        move(R('choice.cards'), 'HAND'),
        move(X('PLAYER_CARDS', S, ['SPECIAL_ZONE'], '妙笔'), 'DISCARD_PILE', None)],
      'USE_STORED': [F('FOR_EACH', collection=X('PLAYER_CARDS', S, ['SPECIAL_ZONE'], '妙笔'),
        effects=[F('USE_CARD', player=O, cards=[R('item')], targets=[S], virtual=False,
         validation=NORMAL_USE, on_illegal='SKIP_NO_FORCED_ILLEGAL_USE')], order='PLACEMENT_ORDER')]})],
    condition=X('GT', X('COUNT', X('PLAYER_CARDS', S, ['SPECIAL_ZONE'], '妙笔')), 0), optional=False),
    dependencies=['MIAOBI_STORED_TRICK_USE_TIMING_OVERRIDE_NOT_SPECIFIED']),
 '慧心': spec(hook('TURN_START', [F('GRANT_SKILL', player=O,
    skill=X('SELECT', ['集智', '祭风'], {'index': X('MOD', X('EQUIPMENT_COUNT', O), 2)}),
    expires='TURN_END', source_skill='慧心')], optional=False)),
 '集智': spec(hook('CARD_USING', [draw()], condition=X('AND', OWN,
    X('SKILL_ENABLED', O, '集智'), X('CARD_IN', C, ['NORMAL_TRICK'])))),
 '祭风': spec(active([gain({'categories': ['锦囊牌']}, random=True)],
    condition=X('SKILL_ENABLED', O, '祭风'), choices=[cards(zones=['HAND'])],
    costs=[discard()], limits=[L(1)])),
}

# Intelligence: resources live in character state, not the global world rules.
RULES['极郭嘉'] = {
 '算略': spec(B('PHASE_ACTIVE_WINDOW', [F('TRANSFORM_CARD', materials={'owner': O,
    'zones': ['HAND', 'EQUIPMENT'], 'count': 1},
    outputs=['LAST_BASIC_OR_NORMAL_TRICK'], output_name=X('CARD_PROPERTY',
        X('LAST_CARD', O, 'TURN'), 'name'),
    attribute_policy={'suit': 'NONE', 'rank': 'UNRESOLVED', 'color': 'MATERIAL_AGREEMENT'},
    validation=NORMAL_USE, targets=R('choice.targets'))],
    condition=X('AND', X('GE', X('MARK', O, '谋略值'), 1),
      X('CARD_IN', X('LAST_CARD', O, 'TURN'), ['BASIC', 'NORMAL_TRICK'])),
    costs=[F('ADD_MARK', player=O, mark='谋略值', value=-1)], limits=[L(1, 'TURN')],
    kind='TRANSFORMATION')),
 '定策': spec(hook('MATCH_START', [F('ADD_MARK', player=O, mark='谋略值', value=3)],
    condition=True, optional=False), hook('TURN_END', [F('ADD_MARK', player=O,
    mark='谋略值', value=X('COUNT', X('USED_CATEGORIES', O, 'TURN')))],
    condition=True, optional=False)),
}
RULES['极姜维'] = {
 '鼓进': spec(hook('TURN_END', [F('ADD_MARK', player=O, mark='谋略值', value=2)],
    condition=X('NOT', X('HISTORY', 'TARGET_OF_OTHERS_CARD', O, 'TURN')), optional=False),
    hook('SLASH_DODGED', [F('ADD_MARK', player=O, mark='谋略值', value=2)],
      condition=X('AND', HIT, X('NE', S, O)), optional=False)),
 '屈谋': spec(hook('PHASE_START_PLAY', [
    F('CHOOSE', id='mode', cases={
      'BAN_BASIC_BUFF_NORMAL_TRICK': [F('LET', name='forbidden', value='基本牌'),
                                     F('LET', name='benefit', value='普通锦囊牌')],
      'BAN_TRICK_BUFF_BASIC': [F('LET', name='forbidden', value='锦囊牌'),
                              F('LET', name='benefit', value='基本牌')]}),
    modifier('card_operation_prohibited', True, operation='SET',
      operations=['USE', 'PLAY', 'DISCARD'], category=R('local.forbidden')),
    modifier('card_use_overrides', {'distance_unlimited': True, 'quota_unlimited': True,
       'counts_quota': True, 'extra_target_count': 1}, operation='SET',
      category=R('local.benefit'), remaining_uses=3, expires='NEXT_MATCHING_EVENT')],
    choices=[enum('mode', ['BAN_BASIC_BUFF_NORMAL_TRICK', 'BAN_TRICK_BUFF_BASIC'])],
    duration='TURN_END'), dependencies=['QUMOU_NEXT_THREE_CARD_BUFF_EXPIRY_NOT_SPECIFIED']),
}
RULES['极周瑜'] = {
 '英锐': spec(hook('PHASE_END_DRAW', [F('ADD_MARK', player=O, mark='谋略值', value=4)],
    optional=False), hook('DEATH_END', [F('ADD_MARK', player=O, mark='谋略值', value=4)],
    condition=X('EQ', R('event.payload.killer'), O), optional=False)),
 '焚离': spec(active([F('SELECT_CARDS', choice=cards('removed', owner=R('choice.targets'),
      min=X('COUNT', R('choice.targets')), max=X('COUNT', R('choice.targets')),
      each_owner_count=1), player=O), discard(R('choice.removed')),
    if_(X('AND', X('EQ', X('COUNT', R('choice.removed')), 2),
      X('EQ', X('COUNT', X('DISTINCT', X('CARD_PROPERTY', R('choice.removed'), 'color'))), 1),
      X('GE', X('MARK', O, '谋略值'), 2)),
      [F('CHOOSE', id='burn', player=O, optional=True, cases={True: [
        F('ADD_MARK', player=O, mark='谋略值', value=-2),
        F('FOR_EACH', collection=R('choice.targets'), order='OWNER_CHOICE',
          effects=[damage(R('item'), nature='FIRE')])], False: []})])],
    condition=X('GE', X('MARK', O, '谋略值'), 2),
    choices=[target('targets', min=1, max=2, pair_condition=X('SEAT_ADJACENT',
      R('choice.targets')), require_cards=True)],
    costs=[F('ADD_MARK', player=O, mark='谋略值', value=-2)], limits=[L(1)])),
}
RULES['极诸葛亮'] = {
 '三顾': spec(hook('AFTER_BECOME_TARGET', [F('ADD_STATE', name='targeted_card_count', value=1),
    if_(X('EQ', X('MOD', st('targeted_card_count'), 3), 0),
     [F('ADD_MARK', player=O, mark='谋略值', value=3),
      F('PRIVATE_VIEW', player=O, cards=X('TOP_CARDS', 3), result='viewed'),
      F('REORDER_DECK', cards=R('local.viewed'), top=R('choice.top'), bottom=R('choice.bottom'),
        partition='ALL_DISTINCT_UIDS_EXACTLY_ONCE', visibility=[O])])],
    condition=HIT, optional=False), states={'targeted_card_count': {'initial': 0, 'scope': 'MATCH'}}),
 '演势': spec(active([F('DRAW', player=O, count=1, endpoint=R('choice.endpoint'), result='drawn'),
    F('ANNOTATE_CARD', cards=R('local.drawn'), tag='演势',
    endpoint=R('choice.endpoint'), duration='PHASE_END')], choices=[enum('endpoint', ['TOP', 'BOTTOM'])],
    limits=[L(1)]), hook('CARD_USE_END', [discard(),
    F('DRAW', player=O, count=1, endpoint=X('ENDPOINT', C, 'OPPOSITE')), F('ANNOTATE_CARD',
      cards=R('local.drawn'), tag='演势', endpoint=X('ENDPOINT', C, 'OPPOSITE'), duration='PHASE_END')],
    condition=X('AND', OWN, PLAY, X('HISTORY', 'THIS_CARD_DRAWN_BY_YANSHI_IN_PHASE', O, 'EVENT')),
    choices=[cards()], limits=[L(1, 'CARD_USE')])),
}
RULES['极陆逊'] = {
 '谦谋': spec(hook('MATCH_START', [discard(), F('ADD_MARK', player=O, mark='谋略值',
    value=X('MUL', 3, X('COUNT', R('choice.cards'))))], condition=True,
    choices=[cards(zones=['HAND'], min=0, max=2)]), hook('COUNTER_CHANGED', [draw(2)],
    condition=X('AND', X('EQ', R('event.payload.counter'), '谋略值'), OWN,
      X('EQ', X('MARK', O, '谋略值'), X('HAND_COUNT', O))), optional=False)),
 '帷幄': spec(active([F('LET', name='x', value=X('MAX', 1, X('MARK', O, '谋略值'))),
    F('CHOOSE', id='mode', cases={'DAMAGE': [damage(R('choice.target'))],
     'DISCARD': [F('SELECT_CARDS', choice=cards('self'), player=O),
        F('SELECT_CARDS', choice=cards('other', owner=R('choice.target')), player=R('choice.target')),
        discard(R('choice.self')), discard(R('choice.other'), actor=R('choice.target'))]}),
    F('ADD_MARK', player=O, mark='谋略值', value=2)], choices=[target(),
      enum('mode', ['DAMAGE', 'DISCARD'])], condition=X('OR',
        X('AND', X('EQ', R('choice.mode'), 'DAMAGE'),
          X('GT', X('HAND_COUNT', R('choice.target')), X('MAX', 1, X('MARK', O, '谋略值')))),
        X('AND', X('EQ', R('choice.mode'), 'DISCARD'),
          X('LT', X('HAND_COUNT', R('choice.target')), X('MAX', 1, X('MARK', O, '谋略值'))))),
    limits=[L(1, 'PHASE', ['owner', 'skill_id', 'choice.mode'])])),
}
RULES['极王异'] = {
 '佐卿': spec(active([gain({'names': ['杀']}, player=R('choice.target')),
    F('LET', name='x', value=X('MAX', 1, X('LOST_HP', O))),
    F('SUBSCRIBE', node=R('choice.trigger'), player=R('choice.target'),
       condition=X('CARD_IS', C, '杀'), effects=[draw(2, R('choice.target'))],
       remaining=R('local.x'), expires='NEXT_MATCHING_EVENT')],
    choices=[target(), enum('cost', ['LOSE_HP', 'DISCARD_EQUIPMENT']),
        enum('trigger', ['CARD_USING', 'CARD_PLAYING'])],
    costs=[F('CHOOSE', id='cost', cases={'LOSE_HP': [F('LOSE_HP', target=O, amount=1)],
       'DISCARD_EQUIPMENT': [F('SELECT_CARDS', choice=cards(categories=['装备牌']), player=O), discard()]})],
    limits=[L(1, 'PHASE', ['owner', 'skill_id', 'choice.target'])])),
 '谏仇': spec(hook('AFTER_DAMAGE', [F('SUBSCRIBE', node='CARD_USE_END',
    key=R('event.payload.card_use'), consume='ONCE', expires='CARD_USE_END',
    effects=[use('决斗', player=T, targets=[S])])],
    condition=X('AND', X('CARD_IN', C, SLASH + ['决斗']), X('LIVING_SOURCE')),
    limits=[L(2, 'ROUND')])),
}
RULES['极鲁肃'] = {
 '虑远': spec(hook('AFTER_CARD_MOVE', [gain({'names': [R('choice.name')]}, player=T),
    F('ANNOTATE_CARD', cards=R('local.gained'), tag='虑远', duration='PERSISTENT')],
    condition=X('AND', X('NOT', X('PHASE_IS', 'DRAW', T)),
      X('FIRST_EVENT', 'GAIN_CARDS_OUTSIDE_DRAW_PHASE', T, 'TURN'),
      X('EQ', X('COUNT_MATCHING', X('PLAYER_CARDS', T, ['HAND']), {'tag': '虑远'}), 0)),
    choices=[enum('name', ['杀', '闪'])], limits=[L(1, 'TURN')])),
 '合纵': spec(active([F('CHOOSE', id='mode', cases={
    'SLASH': [F('SELECT_CARDS', choice=cards(owner=R('choice.target'), zones=['HAND'],
        names=SLASH, physical=True, transformed=False), player=R('choice.target'), optional=True),
      F('USE_CARD', player=R('choice.target'), cards=R('choice.cards'), virtual=False,
        targets=R('choice.slash_targets'), validation=NORMAL_USE,
        overrides={'distance_unlimited': True, 'quota_unlimited': True, 'counts_quota': False})],
    'RECAST_DODGE': [F('RECAST', cards=X('SELECT',
       X('PLAYER_CARDS', R('choice.target'), ['HAND']), {'names': ['闪']}))]}),
    if_(X('GT', X('COUNT', R('local.cards_lost_by_child')), 0),
       [F('CHOOSE', id='draw_reward', optional=True, cases={True: [draw(1, R('choice.target'))], False: []})])],
    choices=[target(), enum('mode', ['SLASH', 'RECAST_DODGE'])],
    limits=[L(1, 'PHASE', ['owner', 'skill_id', 'choice.mode'])])),
}
RULES['极荀攸'] = {
 '帷谟': spec(hook('MATCH_START', [F('LET', name='x', value=X('MIN', 3, X('COUNT', X('PLAYERS', 'MATCH')))),
    draw(R('local.x')), F('SELECT_CARDS', choice=cards(zones=['HAND'],
      min=R('local.x'), max=R('local.x')), player=O),
    move(R('choice.cards'), 'SPECIAL_ZONE', special='帷谟', face_up=True)], condition=True, optional=False),
    hook('AFTER_CARD_MOVE', [draw()], condition=X('AND',
      X('HISTORY', 'HAND_OR_WEIMO_COUNT_CHANGED_BY_EVENT', O, 'EVENT'),
      X('EQ', X('HAND_COUNT', O), X('COUNT', X('PLAYER_CARDS', O, ['SPECIAL_ZONE'], '帷谟')))),
      optional=False, limits=[L(2, 'TURN'), L(4, 'ROUND')]),
    hook('AFTER_CARD_MOVE', [move(R('choice.weimo'), 'HAND')],
      condition=X('AND', ME, X('HISTORY', 'HAND_OR_WEIMO_COUNT_CHANGED_BY_EVENT', O, 'EVENT'),
      X('EQ', X('HAND_COUNT', O), X('COUNT', X('PLAYER_CARDS', O, ['SPECIAL_ZONE'], '帷谟')))),
      choices=[cards('weimo', zones=['SPECIAL_ZONE'], special='帷谟')]),
    dependencies=['WEIMO_EQUALITY_SUBBRANCH_SNAPSHOT_ORDER']),
 '览策': spec(active([move(R('choice.cards'), 'SPECIAL_ZONE', special='帷谟', face_up=True),
    use(R('choice.name'), targets=R('choice.targets'), optional=True,
        target_count_max=X('SUM', X('CARD_PROPERTY', R('choice.cards'), 'legal_target_count')))],
    choices=[cards(min=0, max=2), enum('name', X('AVAILABLE_NAMES', 'NORMAL_TRICK'))], limits=[L(1)]),
    dependencies=['LANCe_MATERIAL_TARGET_COUNT_CONTEXT_NOT_SPECIFIED']),
}
RULES['极荀彧'] = {
 '王佐': spec(*[hook('PHASE_START_' + p, [F('SKIP_PHASE', player=O, phase=p, occurrence='CURRENT'),
    F('INSERT_PHASE', player=R('choice.target'), phase=p, after='CURRENT_SKILL_RESOLUTION',
        counts_as_normal_phase=False)], choices=[target(other=True)], limits=[L(1, 'TURN')])
    for p in ('DRAW', 'PLAY', 'DISCARD')]),
 '举贤': spec(hook('AFTER_CARD_MOVE', [move(X('SELECT', X('GAINED_CARDS', None, 'DISCARD_PILE'),
    {'from_owner_not': O, 'reason_in': ['use', 'play', 'discard']}), 'HAND',
      max_count=3, selection='OWNER_CHOICE_IF_EXCESS')],
    condition=X('AND', ME, X('NE', S, O), X('IN', X('EVENT_REASON'), ['use', 'play', 'discard'])),
    optional=False), dependencies=['JUXIAN_THREE_CARD_CAP_SCOPE_NOT_SPECIFIED']),
 '先识': spec(hook('PHASE_START_DRAW', [F('PRIVATE_VIEW', player=O, cards=X('TOP_CARDS', 3),
    result='viewed'), F('SWAP_CARDS', a=R('choice.hand'), b=R('choice.top'),
    maintain_deck_positions=True, equal_counts=True, simultaneous=True)],
    condition=X('NE', S, O), choices=[cards('hand', zones=['HAND'], min=0, max=3),
      cards('top', owner=None, zones=['DRAW_PILE'], min=0, max=X('COUNT', R('choice.hand')),
        allowed=X('TOP_CARDS', 3))], limits=[L(1, 'ROUND')])),
}

# Martial characters whose source has no unresolved tag dependency.
RULES['极吕布'] = {
 '无双': spec(query('slash_response_count', 2, operation='SET'),
             query('duel_response_count', 2, operation='SET')),
 '虓虎': spec(query('slash_extra_target_count', 1),
    active([gain({'names': ['杀']})], choices=[cards(zones=['HAND'])],
           costs=[discard()], limits=[L(1)])),
}
RULES['极张飞'] = {
 '酣兴': spec(hook('CARD_USE_END', [modifier('next_damage_bonus', 1,
    consume='NEXT_DAMAGE_CAUSED')], condition=X('AND', OWN, X('IN', O, X('CARD_TARGETS', C)),
    X('FIRST_EVENT', 'SELF_TARGET_CARD_USE', O, 'TURN')), optional=False,
    duration='NEXT_MATCHING_EVENT')),
 '虎魄': spec(active([F('REVEAL', cards=X('SET_UNION', X('PLAYER_CARDS', O, ['HAND']),
    X('PLAYER_CARDS', R('choice.target'), ['HAND'])), visible_to='ALL'),
    F('CHOOSE', id='mode', cases={
      'COMMON_NAME': [discard(X('SELECT', X('SET_UNION', X('PLAYER_CARDS', O, ['HAND']),
          X('PLAYER_CARDS', R('choice.target'), ['HAND'])), {'name': R('choice.name')}))],
      'OTHER_UNIQUE': [F('SELECT_CARDS', choice=cards(owner=R('choice.target'), zones=['HAND'],
        name_not_in=X('CARD_PROPERTY', X('PLAYER_CARDS', O, ['HAND']), 'name')), player=O), discard()]})],
    choices=[target(other=True), enum('mode', ['COMMON_NAME', 'OTHER_UNIQUE']),
      enum('name', X('SET_INTERSECTION', X('CARD_PROPERTY', X('PLAYER_CARDS', O, ['HAND']), 'name'),
                   X('CARD_PROPERTY', X('PLAYER_CARDS', R('choice.target'), ['HAND']), 'name')),
           when=X('EQ', R('choice.mode'), 'COMMON_NAME'))],
    limits=[L(1, 'PHASE', ['owner', 'skill_id', 'choice.mode'])])),
}
RULES['极马超'] = {
 '弃袍': spec(hook('AFTER_TARGET_SPECIFIED', [F('CHOOSE', id='mode', player=T,
    cases={'DISCARD_EQUIPMENT': [discard(X('PLAYER_CARDS', T, ['EQUIPMENT']), actor=T)],
      'SEAL': [F('DISABLE_SKILL', player=T, skill_class_not='LOCKED', expires='TURN_END'),
        modifier('no_response', True, player=T, operation='SET', expires='CARD_USE_END',
                 card_use=R('event.payload.card_use'))]},
    unavailable={'DISCARD_EQUIPMENT': X('EQ', X('EQUIPMENT_COUNT', T), 0)})],
    condition=X('AND', OWN, X('CARD_IN', C, SLASH)), duration='TURN_END')),
 '追袭': spec(hook('PHASE_START_FINISH', [use('杀')], condition=X('AND', OWN,
    X('ALL', X('PLAYERS', 'LIVING_OTHER'), X('IN_ATTACK_RANGE', O, R('item')))),
    choices=[target(other=True)]), B('RULE_QUERY', [modifier('distance', 1, operation='SET',
    predicate=X('NO_MOUNT', R('query.target')), expires='PERSISTENT')],
    optional=False, property='distance', duration='PERSISTENT')),
}
RULES['极许褚'] = {
 '虎侯': spec(query('duel_opponent_play_prohibited', '杀', operation='SET'),
    B('PHASE_ACTIVE_WINDOW', [F('TRANSFORM_CARD', materials={'owner': O,
      'zones': ['HAND', 'EQUIPMENT'], 'count': 1, 'categories': ['装备牌']},
      outputs=['杀'], targets=R('choice.targets'), validation=NORMAL_USE,
      attribute_policy={'suit': 'NONE', 'rank': 'UNRESOLVED', 'color': 'MATERIAL_AGREEMENT'})],
      kind='TRANSFORMATION'),
    B('RESPONSE_WINDOW_OPEN', [F('TRANSFORM_CARD', materials={'owner': O,
      'zones': ['HAND', 'EQUIPMENT'], 'count': 1, 'categories': ['装备牌']},
      outputs=['杀'], response_window=R('event.window_id'), validation=['NORMAL_RESPONSE'],
      attribute_policy={'suit': 'NONE', 'rank': 'UNRESOLVED', 'color': 'MATERIAL_AGREEMENT'})],
      kind='TRANSFORMATION', responses=['杀']),
    hook('DAMAGE_CAUSING', [F('EVENT_ADD', field='amount', value=X('HISTORY',
      'HUHOU_MATERIAL_COUNT_FOR_CURRENT_CARD_OR_DUEL_EXCHANGE', O, 'CARD_USE'))],
      condition=X('AND', OWN, X('CARD_IN', C, SLASH + ['决斗'])), optional=False)),
 '武卫': spec(hook('PHASE_START_FINISH', [F('SUBSCRIBE', node='AFTER_BECOME_TARGET',
    condition=X('AND', X('EQ', T, R('choice.target')), X('CARD_IN', C, ['DAMAGE_CARD']),
      X('LE', X('HP', T), X('HP', O)), X('NOT', X('HISTORY', 'CARD_CREATED_BY_WUWEI', C, 'EVENT'))),
    effects=[F('NULLIFY_CARD_EFFECT', target=T, card=C), F('SUBSCRIBE', node='CARD_USE_END',
      key=R('event.payload.card_use'), consume='ONCE', expires='CARD_USE_END',
      effects=[use('决斗', player=S, targets=[O], provenance='武卫')])],
    expires='OWNER_NEXT_TURN_START')], choices=[target()], duration='OWNER_NEXT_TURN_START')),
}
RULES['极孙策'] = {
 '讨逆': spec(hook('PHASE_START_PLAY', [F('LOSE_HP', target=O, amount=R('choice.hp')),
    draw(R('choice.hp')), F('FOR_EACH', collection=R('choice.targets'),
      effects=[F('ADD_MARK', player=R('item'), mark='讨逆', value=1)]),
    modifier('hand_limit', X('MAX_HP', O), operation='SET')],
    choices=[choice('hp', 'INTEGER', {'min': 1, 'max': None}),
      target('targets', other=True, min=0, max=R('choice.hp'))], duration='TURN_END')),
 '鼎业': spec(hook('PHASE_START_FINISH', [F('RECOVER', target=O,
    amount=X('COUNT', X('HISTORY', 'OTHER_PLAYERS_DAMAGED', O, 'TURN')))], optional=False)),
 '平江': spec(active([F('ADD_MARK', player=R('choice.target'), mark='讨逆', value=-1),
    F('DEFER', node='CARD_USE_END', child=use('决斗'), effects=[
      if_(X('EQ', R('child.duel_winner'), O),
       [modifier('duel_response_count', 1), modifier('duel_damage', 1)],
       [F('DISABLE_SKILL', player=O, skill='平江', expires='TURN_END')])])],
    choices=[target(required_mark='讨逆')], limits=[L(1, 'TURN')], duration='TURN_END')),
}
RULES['极太史慈'] = {
 '绞锋': spec(hook('PHASE_START_PLAY', [F('CHOOSE', id='modes', multiple=True,
    cases={'GAIN_WINE': [gain({'names': ['杀']}), use('酒', targets=[O]),
        use('酒', player=R('choice.target'), targets=[R('choice.target')])],
      'EXTRA_TARGET': [modifier('required_extra_target', R('choice.target'), operation='SET',
         card_names=SLASH + ['决斗'])]}),
    if_(X('EQ', X('COUNT', R('choice.modes')), 2),
      [F('USE_CARD', player=R('choice.target'), name=R('choice.slash'),
       virtual=False, optional=True, targets=R('choice.slash_targets'), validation=NORMAL_USE,
       overrides={'distance_unlimited': True})])],
    choices=[target(other=True), choice('modes', 'ENUM_SET',
      {'values': ['GAIN_WINE', 'EXTRA_TARGET'], 'min': 1, 'max': 2})], duration='TURN_END')),
 '赍志': spec(hook('AFTER_DAMAGE_CAUSED', [modifier('phase_draw_count', 2,
    player=R('choice.target'), expires='TARGET_NEXT_DRAW_PHASE'),
    modifier('slash_limit', 2, player=R('choice.target'), expires='TARGET_NEXT_PLAY_PHASE')],
    condition=X('AND', OWN, X('CARD_IN', C, SLASH + ['决斗'])), choices=[target()],
    limits=[L(1, 'ROUND', ['owner', 'skill_id', 'choice.target'])]),
    hook('DEATH_END', [F('GRANT_SKILL', player=R('choice.target'), skill='赍志',
      expires='MATCH_END', transferable=True)], condition=HIT,
      choices=[target(other=True)])),
}

# Power and aspiration without multiplayer-contest / growth / strong-attack tags.
RULES['极何太后'] = {
 '覆胤': spec(hook('MATCH_START', [F('ADD_MARK', player=R('choice.target'), mark='覆胤', value=1)],
    condition=True, choices=[target(other=True)]), hook('PHASE_START_DRAW', [
      F('SKIP_PHASE', player=S, phase='DRAW', occurrence='CURRENT')],
      condition=X('AND', X('GT', X('MARK', S, '覆胤'), 0),
        X('FIRST_EVENT', 'DRAW_PHASE', S, 'TURN')), optional=False),
    hook('DRAW_MODIFY', [F('EVENT_ADD', field='count', value=2),
      F('SUBSCRIBE', node='DRAW_END', key=R('event.event_id'), consume='ONCE',
      effects=[if_(X('GT', X('COUNT', X('PLAYERS', {'mark': '覆胤'})), 0),
       [F('SELECT_CARDS', choice=cards(min=2, max=2, allowed=R('child.drawn')), player=O),
        move(R('choice.cards'), 'HAND', X('PLAYERS', {'mark': '覆胤'}))])], expires='CURRENT_EVENT')],
      condition=X('AND', HIT, X('EQ', X('EVENT_REASON'), 'phase_draw')), optional=False)),
 '强忌': spec(hook('AFTER_CARD_MOVE', [if_(X('IN', R('choice.suit'), X('SUIT_MAJORITY', T)),
      [damage(T)])], condition=X('AND', X('NE', T, O), X('NE', X('TURN_ACTOR'), T),
        X('GT', X('COUNT', X('GAINED_CARDS', T, 'HAND')), 0)),
      choices=[enum('suit', ['spade', 'heart', 'club', 'diamond'])], limits=[L(2, 'TURN')])),
}
RULES['志曹操'] = {
 '贰材': spec(hook('RECOVER_MODIFY', [F('EVENT_ADD', field='amount', value=1)],
    condition=X('AND', X('EQ', st('will'), 'XI'), X('OWNER_USED_CARD', O),
       X('LT', X('HP', T), X('HP', O))), optional=False,
    limits=[L(1, 'ROUND', ['owner', 'skill_id', 'event.target'])]),
    hook('DAMAGE_CAUSING', [F('EVENT_ADD', field='amount', value=1)],
      condition=X('AND', OWN, X('EQ', st('will'), 'JIN'), X('OWNER_USED_CARD', O),
        X('LT', X('HAND_COUNT', T), X('HAND_COUNT', O))), optional=False,
      limits=[L(1, 'ROUND', ['owner', 'skill_id', 'event.target'])]),
    hook('CARD_USE_END', [F('SET_SKILL_OUTPUTS', skill='济时', operation='ADD_UNIQUE',
       name=R('choice.name')), draw(2), F('SWITCH_STATE', name='will', states=['XI', 'JIN']),
       F('SNAPSHOT_HAND', player=O, state='will_hand_snapshot')],
      condition=X('AND', OWN, X('EQ', X('COUNT', X('SET_INTERSECTION',
       X('PLAYER_CARDS', O, ['HAND']), st('will_hand_snapshot'))), 0)),
      choices=[enum('name', X('AVAILABLE_NAMES', 'BASIC'), exclude=st('jishi_names'))]),
    hook('MATCH_START', [F('SNAPSHOT_HAND', player=O, state='will_hand_snapshot')],
      condition=True, optional=False), states={'will': {'initial': 'XI', 'scope': 'MATCH'},
       'will_hand_snapshot': {'initial': [], 'scope': 'MATCH'},
       'jishi_names': {'initial': ['桃'], 'scope': 'MATCH'}}),
 '权时': spec(hook('AFTER_DAMAGE', [gain({'rank_min': 6, 'rank_max': 9},
    X('COUNT', st('jishi_names')), result='quanshi'),
    F('SELECT_CARDS', choice=cards('give', zones=['HAND'], min=0,
      max=X('COUNT', R('local.quanshi')), allowed=R('local.quanshi')), player=O, optional=True),
    if_(X('AND', X('LIVING_SOURCE'), X('GE',
      X('SUM', X('NAME_LENGTH', R('choice.give'))), X('NAME_LENGTH', C))),
      [move(R('choice.give'), 'HAND', S), move(X('OBTAINABLE', X('CARD_SUBCARDS', C)), 'HAND')])],
    condition=HIT, limits=[L(1, 'TURN')])),
 '济时': spec(B('PHASE_ACTIVE_WINDOW', [F('CHOOSE', id='pay_hp',
    value=st('jishi_pay_hp_next'), cases={True: [F('LOSE_HP', target=O, amount=1)], False: []}),
    use(R('choice.name')), state('jishi_pay_hp_next', True, 'ROUND')],
    choices=[enum('name', st('jishi_names')), cards()], costs=[discard()],
    limits=[L(1, 'ROUND', ['owner', 'skill_id', 'choice.name'])]),
    B('DYING_RESPONSE', [if_(st('jishi_pay_hp_next'), [F('LOSE_HP', target=O, amount=1)]),
    use(R('choice.name'), targets=[R('event.dying_player')]), state('jishi_pay_hp_next', True, 'ROUND')],
    choices=[enum('name', st('jishi_names')), cards()], costs=[discard()],
    limits=[L(1, 'ROUND', ['owner', 'skill_id', 'choice.name'])]),
    states={'jishi_pay_hp_next': {'initial': False, 'scope': 'ROUND'}}),
}
RULES['志曹节'] = {
 '违器': spec(hook('MATCH_START', [state('weiqi_target', R('choice.target'))],
    condition=True, choices=[target(other=True)], optional=False),
    hook('PHASE_START_PLAY', [F('PRIVATE_VIEW', player=O, cards=X('PLAYER_CARDS', S, ['HAND'])),
      F('ANNOTATE_CARD', cards=R('choice.watched'), tag='违器', duration='TURN_END', visibility=[O]),
      F('SUBSCRIBE', node='CARD_USE_END', condition=X('AND',
        X('EQ', S, st('weiqi_target')), X('HISTORY', 'WEIQI_WATCHED_CARD', C, 'EVENT')),
      effects=[if_(X('EQ', st('will'), 'XI'),
        [F('SELECT_CARDS', choice=cards(owner=S, zones=['HAND']), player=S), move(R('choice.cards'), 'HAND')],
        [F('SELECT_CARDS', choice=cards('same_name', zones=['HAND'],
           names=[X('CARD_PROPERTY', C, 'name')]), player=O, optional=True),
         F('USE_CARD', player=O, cards=R('choice.same_name'), virtual=False,
           targets=R('choice.targets'), optional=True, validation=GRANTED_USE)])], expires='TURN_END')],
      condition=X('EQ', S, st('weiqi_target')),
      choices=[cards('watched', owner=S, zones=['HAND'], min=0, max=X('HP', O))]),
    states={'will': {'initial': 'XI', 'scope': 'MATCH'},
      'will_shift_limit': {'initial': 1, 'scope': 'MATCH'},
      'weiqi_target': {'initial': None, 'scope': 'MATCH'}},
    dependencies=['YIZHI_GENERIC_ACTIVATION_WINDOW_NOT_SPECIFIED']),
 '向义': spec(hook('AFTER_DAMAGE_CAUSED', [draw(2)],
    condition=X('EQ', S, st('weiqi_target')), limits=[L(1, 'TURN', ['owner', 'skill_id', 'DAMAGE_BY_WEIQI'])]),
    hook('AFTER_DAMAGE_CAUSED', [draw(X('MAX', 0, X('SUB', X('MIN', 5, X('HAND_COUNT', O)),
       X('HAND_COUNT', st('weiqi_target')))), st('weiqi_target'))],
       condition=X('AND', OWN, X('NOT', ME)),
       limits=[L(1, 'TURN', ['owner', 'skill_id', 'OWNER_OUTSIDE_TURN_DAMAGE'])])),
}
RULES['志伏皇后'] = {
 '危鸾': spec(hook('TURN_START', [F('FOR_EACH', collection=st('weilan_effects'),
    effects=[modifier(R('item.property'), R('item.value'), player=R('choice.allocation'),
                      expires='ROUND_END', allocation='WHOLE_BONUS_TO_ONE_OF_TWO_PLAYERS')]),
    if_(X('NE', X('SUM', X('SELECT', R('choice.allocation'), {'player': O, 'field': 'value'})),
          X('SUM', X('SELECT', R('choice.allocation'), {'player': R('choice.target'), 'field': 'value'}))),
        [F('LOSE_HP', target=O, amount=1), F('LOSE_HP', target=R('choice.target'), amount=1)])],
    condition=X('ROUND_BOUNDARY', 'START'), choices=[target(other=True),
      choice('allocation', 'ALLOCATION', {'resources': st('weilan_effects'),
        'recipients': [O, R('choice.target')], 'each_resource_indivisible': True})], duration='ROUND_END'),
    states={'weilan_effects': {'initial': [{'property': p, 'value': 1} for p in
      ('phase_draw_count', 'hand_limit', 'slash_limit', 'attack_range')], 'scope': 'MATCH'}}),
 '纾隤': spec(active([modifier('ordinary_trick_target_prohibited', True,
    player=R('choice.target'), expires='UNTIL_RECOVER', operation='SET',
    other_users_only=True, remove_on_owner_death=True)], choices=[target()],
    limits=[L(1, 'MATCH')], kind='LIMITED', duration='UNTIL_RECOVER')),
 '祛僭': spec(active([F('DEFER', node='CARD_USE_END', child=use('杀'),
    effects=[if_(X('GT', R('child.damage_total'), 0), [F('CHOOSE', id='remove', player=O,
      optional=True, selector=st('weilan_effects'), effects=[
        state('weilan_effects', X('SELECT', st('weilan_effects'), {'exclude': R('choice.remove')})),
        F('FOR_EACH', collection=st('weilan_effects'), effects=[F('ADD_STATE',
          name='weilan_effects', key=R('item.property'), value=1)])])])])],
    choices=[target(other=True)], limits=[L(1)])),
}
RULES['志朱士行'] = {
 '寻经': spec(active([F('PRIVATE_VIEW', player=O, cards=X('TOP_CARDS', 1), result='viewed'),
    F('LET', name='giver', value=X('PREVIOUS_SEAT', O)),
    F('LET', name='gained', value=[]),
    F('REPEAT_UNTIL', max_iterations=None, body=[
      F('SELECT_CARDS', choice=cards(owner=R('local.giver')), player=R('local.giver')),
      move(R('choice.cards'), 'HAND'), F('ADD_STATE', name='resolution.gained', value=R('choice.cards')),
      if_(X('EQ', X('CARD_PROPERTY', R('choice.cards'), 'suit'),
          X('CARD_PROPERTY', R('local.viewed'), 'suit')), [F('STOP', reason='MATCHING_SUIT')]),
      F('CHOOSE', id='continue', player=O, optional=True,
        cases={False: [F('STOP', reason='PASS')], True: []}),
      F('LET', name='giver', value=X('PREVIOUS_SEAT', R('local.giver')))],
      stop_condition=False),
    if_(X('HISTORY', 'XUNJING_GAINED_MATCHING_SUIT', O, 'EVENT'),
      [F('SELECT_CARDS', choice=target(other=True), player=O),
       F('SELECT_CARDS', choice=cards(zones=['HAND'], min=X('COUNT', R('local.gained')),
        max=X('COUNT', R('local.gained'))), player=O), move(R('choice.cards'), 'HAND', R('choice.target'))])],
    limits=[L(1)]), dependencies=['XUNJING_EMPTY_HAND_PREDECESSOR_RULE_NOT_SPECIFIED',
                                'XUNJING_CYCLE_RETURN_TO_OWNER_RULE_NOT_SPECIFIED']),
 '求索': spec(hook('TURN_START', [gain({'rank': 2, 'category_not': '装备牌'},
    zones=['DRAW_PILE', 'DISCARD_PILE'], result='quest'),
    state('quest_card', R('local.quest'))], condition=X('AND', OWN,
      X('FIRST_EVENT', 'OWNER_TURN', O, 'MATCH')), optional=False),
    hook('AFTER_CARD_MOVE', [gain({'rank': X('ADD', X('CARD_PROPERTY', st('quest_card'), 'rank'), 1),
        'category_not': '装备牌'}, zones=['DRAW_PILE', 'DISCARD_PILE'], result='quest'),
      if_(X('GT', X('COUNT', R('local.quest')), 0),
        [state('quest_card', R('local.quest')),
         if_(X('GE', X('HISTORY', 'QUEST_GAINS', O, 'TURN', 'INCLUDING_CURRENT'), 3),
          [modifier('card_operation_prohibited', True, operation='SET',
             cards=R('local.quest'), operations=['USE', 'PLAY', 'DISCARD'])])],
        [F('SET_HAND_LIMIT', player=O, value=None, expires='MATCH_END')])],
      condition=X('IN', st('quest_card'), X('LOST_CARDS', O, 'EVENT')), optional=False),
      states={'quest_card': {'initial': None, 'scope': 'MATCH'}}),
}

SKIPPED = {
 '极曹操': ['ZHULU'], '极曹丕': ['ZHULU'], '极董卓': ['ZHULU'],
 '极刘备': ['ZHULU'], '极孙权': ['ZHULU'], '极袁绍': ['ZHULU'],
 '极司马懿': ['GRANTED_SKILL_VARIANTS'],
 '极典韦': ['FENWU'], '极关羽': ['FENWU'], '极孙尚香': ['FENWU'],
 '极赵云': ['FENWU'], '极祝融': ['FENWU'], '志张角': ['QIANGGONG'],
 '志孙权': ['CHENGQI_JINXUE'], '志徐氏': ['CHENGQI_JINXUE'],
}


# A use-only transformation can also use a dodge/nullification or rescue card.
# Do not add slash-playing branches: "use" is distinct from "play" in the source.
from copy import deepcopy
for _character, _skill, _allowed in (
        ('极蔡文姬', '悲笳', [('PING', ['无懈可击']), ('ZE', ['闪', '桃', '酒'])]),
        ('极郭嘉', '算略', [(None, ['闪', '无懈可击', '桃', '酒'])])):
    _model = RULES[_character][_skill]
    _originals = [b for b in _model['branches'] if b['activation_type'] == 'TRANSFORMATION']
    for _index, (_mode, _names) in enumerate(_allowed):
        for _event, _responses in (('RESPONSE_WINDOW_OPEN', [n for n in _names if n in ('闪', '无懈可击')]),
                                  ('DYING_RESPONSE', [n for n in _names if n in ('桃', '酒')])):
            if not _responses:
                continue
            _b = deepcopy(_originals[_index])
            _b['timing'] = [{'event': _event, 'responses': _responses}]
            # Replace only the active-window guards; retain transformation predicates.
            _predicate = _b['conditions']['args'][-1]
            _b['conditions'] = X('AND', _predicate,
                X('IN', R('choice.name') if _character == '极蔡文姬'
                    else X('CARD_PROPERTY', X('LAST_CARD', O, 'TURN'), 'name'), _responses),
                X('EQ', R('event.response_action'), 'USE_CARD'))
            _model['branches'].append(_b)
    for _index, _b in enumerate(_model['branches']):
        _b['branch_id'] = f'B{_index:02d}'

_model = RULES['极曹植']['遨想']
_b = deepcopy(_model['branches'][0])
_b['timing'] = [{'event': 'DYING_RESPONSE', 'responses': ['酒']}]
_b['conditions'] = X('EQ', R('event.dying_player'), O)
_b['branch_id'] = 'B01'
_model['branches'].append(_b)

_model = RULES['志曹操']['济时']
_b = deepcopy(_model['branches'][0])
_b['timing'] = [{'event': 'RESPONSE_WINDOW_OPEN', 'responses': ['闪']}]
_b['conditions'] = X('AND', X('IN', R('choice.name'), st('jishi_names')),
    X('EQ', R('choice.name'), R('event.requested_response')),
    X('EQ', R('event.response_action'), 'USE_CARD'))
_b['branch_id'] = 'B02'
_model['branches'].append(_b)

from scripts.ji_zhi_additional_specs import EXTRA_RULES
RULES['志曹操']['贰材']['mechanisms'] = ['YIZHI']
RULES['志曹节']['违器']['mechanisms'] = ['YIZHI']
RULES.update(EXTRA_RULES)
for _name in EXTRA_RULES:
    SKIPPED.pop(_name)
