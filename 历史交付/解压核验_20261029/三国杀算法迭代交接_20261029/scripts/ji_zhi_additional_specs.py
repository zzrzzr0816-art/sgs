"""Character IR unlocked by the five user-supplied mechanism screenshots."""
from scripts.ji_zhi_rule_specs import (
    B, F, X, R, L, O, S, T, C, SLASH, OWN, HIT, ME, PLAY, GRANTED_USE,
    spec, active, hook, query, target, cards, enum, choice, use, draw, move,
    discard, state, st, if_, gain, modifier, damage,
)


def fenwu():
    return L(X('MIN', 5, X('ADD', 1, X('ROUND_DAMAGE', O, 'DEALT'),
                                      X('ROUND_DAMAGE', O, 'RECEIVED'))), 'ROUND')


def contest(participants, result='contest', **extra):
    return F('ZHULU', participants=participants, result=result,
             material={'owner': 'EACH_PARTICIPANT', 'zones': ['HAND'], 'count': 1},
             choices_visibility='PRIVATE_UNTIL_ALL_SUBMITTED', reveal='SIMULTANEOUS',
             winner='UNIQUE_MAX_EFFECTIVE_RANK', normal_pindian_validation=True, **extra)


def grown(skill, condition):
    return X('AND', X('LT', X('COUNTER', O, skill, 'MATCH'), 2),
       X('OR', X('EQ', X('COUNTER', O, skill, 'MATCH'), 0), condition))


EXTRA_RULES = {}
EXTRA_RULES['极曹操'] = {
 '煮酒': spec(active([F('SELECT_CARDS', choice=cards('their', owner=R('choice.target'), zones=['HAND']),
      player=R('choice.target')), F('LET', name='same_color', value=X('EQ',
       X('CARD_PROPERTY', R('choice.mine'), 'color'), X('CARD_PROPERTY', R('choice.their'), 'color'))),
    F('SWAP_CARDS', a=R('choice.mine'), b=R('choice.their'), simultaneous=True),
    if_(R('local.same_color'), [F('RECOVER', target=O, amount=1)], [damage(R('choice.target'))])],
    choices=[target(other=True, requires_hand=True), cards('mine', zones=['HAND'])], limits=[L(1)])),
 '得鹿': spec(active([contest(X('SET_UNION', [O], R('choice.targets')),
    rank_modifiers=[{'player': O, 'operation': 'ADD', 'value': X('ADD', 1, X('COUNT', R('choice.targets')))}]),
    if_(X('NE', R('local.contest.winner'), None), [F('FOR_EACH',
      collection=R('local.contest.non_winners'), order='SEAT_ORDER',
      effects=[gain({'owner': R('item')}, player=R('local.contest.winner'),
        zones=['HAND', 'EQUIPMENT', 'JUDGE'], random=True)])])],
    choices=[target('targets', other=True, min=1, max=4, requires_hand=True,
      condition=X('LE', X('HP', R('item')), X('HP', O)))], limits=[L(1)])),
}
EXTRA_RULES['极曹丕'] = {
 '朝威': spec(active([draw(), contest(X('SET_UNION', [O], R('choice.targets'))),
    if_(X('NE', R('local.contest.winner'), None), [modifier('slash_quota_unlimited', True,
      player=R('local.contest.winner'), operation='SET', remaining_uses=3,
      expires='NEXT_MATCHING_EVENT')]),
    F('FOR_EACH', collection=R('local.contest.non_winners'), order='SEAT_ORDER', effects=[
      F('CHOOSE', id='payment', player=R('item'), cases={
        'GIVE': [F('SELECT_CARDS', choice=cards(owner=R('item')), player=R('item')),
           move(R('choice.cards'), 'HAND')], 'DAMAGE': [damage(R('item'))]})])],
    choices=[target('targets', other=True, min=1, max=3, requires_hand=True)], limits=[L(1)])),
 '恩赦': spec(B('PINDIAN_MODIFY', [F('EVENT_ADD', field='owner_rank',
    value=X('COUNT', st('enshe_obtained_from')))], condition=X('IN', O, R('event.payload.participants')),
    optional=False), hook('DAMAGE_CAUSING', [
      F('LET', name='highest', value=X('SELECT', X('PLAYER_CARDS', T, ['HAND']),
        {'rank': X('MAX_RANK', X('PLAYER_CARDS', T, ['HAND']))})),
      F('LET', name='categories', value=X('DISTINCT', X('CARD_PROPERTY', R('local.highest'), 'category'))),
      move(R('local.highest'), 'HAND'), F('PREVENT_EVENT'),
      F('ADD_STATE', name='enshe_obtained_from', value=T, operation='ADD_UNIQUE'),
      modifier('card_use_prohibited', True, player=T, operation='SET',
        categories=R('local.categories'), expires='TARGET_NEXT_TURN_START')],
    limits=[L(1, 'ROUND', ['owner', 'skill_id', 'event.target'])], duration='TARGET_NEXT_TURN_START'),
    states={'enshe_obtained_from': {'initial': [], 'scope': 'MATCH'}},
    dependencies=['ENSHE_OBTAINED_FROM_COUNT_RESET_SCOPE_NOT_SPECIFIED']),
}
EXTRA_RULES['极董卓'] = {
 '威乘': spec(active([contest(X('SET_UNION', [O], R('choice.targets'))),
    if_(X('NE', R('local.contest.winner'), None), [F('DEFER', node='CARD_USE_END',
      child=use('杀', player=R('local.contest.winner'), targets=R('local.contest.non_winners'),
         overrides={'quota_unlimited': True, 'counts_quota': False,
                    'skill_declared_targets': R('local.contest.non_winners')}), effects=[
      if_(X('GT', X('COUNT', R('child.dodge_users')), 0), [F('FOR_EACH',
        collection=X('SET_DIFFERENCE', R('local.contest.non_winners'), R('child.dodge_users')),
        effects=[F('LOSE_HP', target=R('item'), amount=1)], order='SEAT_ORDER')])])])],
    choices=[target('targets', other=True, min=1,
       max=X('CEIL', X('DIV', X('COUNT', X('ALIVE_PLAYERS')), 2)), requires_hand=True)], limits=[L(1)])),
 '变观': spec(hook('PINDIAN_END', [F('LET', name='eligible', value=X('SELECT',
    R('event.payload.submitted_cards'), {'any_of': ['DAMAGE_CARD', 'BASIC']})),
    move(X('OBTAINABLE', R('local.eligible')), 'HAND'), modifier('card_quota_unlimited', True,
      operation='SET', cards=R('local.eligible'), expires='ROUND_END')],
    condition=X('AND', X('EQ', R('event.payload.subtype'), 'ZHULU'),
      X('IN', O, R('event.payload.participants')), X('FIRST_EVENT', 'ZHULU_PARTICIPATION', O, 'ROUND')),
    optional=False, duration='ROUND_END'), hook('DEATH_END', [contest(X('ALIVE_PLAYERS')),
      F('FOR_EACH', collection=R('local.contest.non_winners'), order='SEAT_ORDER',
        effects=[F('LOSE_HP', target=R('item'), amount=1)])], condition=HIT, optional=False)),
}
EXTRA_RULES['极刘备'] = {
 '圭志': spec(hook('PHASE_START_PREPARE', [contest(X('SET_UNION', [O], R('choice.targets'))),
    if_(X('NE', R('local.contest.winner'), None), [modifier('card_quota_exempt', True,
      player=R('local.contest.winner'), operation='SET',
      remaining_uses=X('COUNT', R('local.contest.non_winners')), expires='TARGET_NEXT_PLAY_PHASE')]),
    if_(X('IN', O, R('local.contest.non_winners')), [gain({'rank_gt':
      R('local.contest.ranks.owner')}, random=True)])],
    choices=[target('targets', other=True, min=1, max=3, requires_hand=True)])),
 '恒毅': spec(hook('AFTER_CARD_MOVE', [F('CHOOSE', id='mode', cases={
    'GIVE': [move(X('OBTAINABLE', R('local.highest_lost')), 'HAND', R('choice.target'))],
    'DRAW': [draw()]})], condition=X('HISTORY', 'LOST_PRE_MOVE_MAX_RANK_HAND_CARD', O, 'EVENT'),
    choices=[enum('mode', ['GIVE', 'DRAW']), target(other=True)], limits=[L(1, 'TURN')]),
    dependencies=['HENGYI_MULTIPLE_MAX_RANK_CARDS_LOST_TOGETHER_SELECTION']),
}
EXTRA_RULES['极孙权'] = {
 '纵阅': spec(active([move(R('choice.cards'), 'DRAW_PILE', None, top=True,
    order=R('choice.order')), contest(R('choice.participants')),
    if_(X('NE', R('local.contest.winner'), None), [draw(2, R('local.contest.winner'))]),
    move(X('OBTAINABLE', X('SELECT', R('local.contest.submitted_cards'), {'owner_not': O})), 'HAND'),
    state('zongyue_activated', True, 'TURN')],
    choices=[cards(min=0, max=3), target('participants', min=X('ADD', 1, X('COUNT', R('choice.cards'))),
      max=X('ADD', 1, X('COUNT', R('choice.cards'))), requires_hand=True)], limits=[L(1)]),
    dependencies=['ZONGYUE_ZERO_MATERIAL_ONE_PARTICIPANT_CONFLICT_WITH_ZHULU_MIN_TWO']),
 '戮衡': spec(hook('PHASE_START_FINISH', [use('杀')], condition=X('AND', OWN,
    st('zongyue_activated')), choices=[target(other=True,
      allowed=X('MAX_HAND_PLAYERS', X('HISTORY', 'ZHULU_PARTICIPANTS', 'ALL', 'TURN'), {'exclude': [O]}))])),
}
EXTRA_RULES['极袁绍'] = {
 '盟首': spec(hook('DAMAGE_RECEIVING', [F('PREVENT_EVENT')],
    condition=X('AND', HIT, X('NE', S, O), X('LE', X('ROUND_DAMAGE', S, 'DEALT'),
      X('ROUND_DAMAGE', O, 'DEALT'))), limits=[L(1, 'ROUND')])),
 '尊北': spec(active([contest(X('ALIVE_PLAYERS')),
    if_(X('NE', R('local.contest.winner'), None), [F('DEFER', node='CARD_USE_END',
      child=use('万箭齐发', player=R('local.contest.winner'), targets=[]),
      effects=[draw(X('COUNT', X('DISTINCT', R('child.damaged_players'))))])])], limits=[L(1)])),
}

_kangyong = [F('REVEAL', cards=X('TOP_CARDS', X('LOST_HP', O)), result='revealed'),
    F('SELECT_CARDS', choice=cards('selected', owner=None, zones=['PROCESSING'],
      allowed=R('local.revealed')), player=O), F('SELECT_CARDS', choice=target(other=True), player=O),
    F('CHOOSE', id='mode', player=R('choice.target'), cases={
      'SELECTED': [move(R('choice.selected'), 'HAND'), modifier('card_operation_prohibited', True,
        player=R('choice.target'), operation='SET', operations=['USE', 'PLAY'],
        color=X('CARD_PROPERTY', R('choice.selected'), 'color'))],
      'REST': [move(X('SET_DIFFERENCE', R('local.revealed'), R('choice.selected')), 'HAND'),
        modifier('card_use_overrides', {'distance_unlimited': True, 'quota_unlimited': True},
          operation='SET', cards=X('SET_DIFFERENCE', R('local.revealed'), R('choice.selected')),
          only_target=R('choice.target'))]}),
    move(X('OBTAINABLE', R('local.revealed'), ['PROCESSING']), 'DISCARD_PILE', None)]
EXTRA_RULES['极典韦'] = {
 '亢勇': spec(active(_kangyong, costs=[F('LOSE_HP', target=O, amount=1)], limits=[fenwu()], duration='TURN_END'),
    hook('AFTER_DAMAGE', _kangyong, condition=HIT, limits=[fenwu()], duration='TURN_END')),
 '勍躯': spec(hook('DYING_ENTER', [F('JUDGE', player=O, condition=X('NOT_IN', R('judgment.suit'),
    X('CARD_PROPERTY', X('HISTORY', 'USED_CARDS', X('TURN_ACTOR'), 'TURN'), 'suit')),
    success=[F('RECOVER', target=O, amount=1)], failure=[])], condition=HIT, limits=[L(1, 'TURN')])),
}
EXTRA_RULES['极关羽'] = {
 '翊汉': spec(active([F('REVEAL', cards=R('choice.revealed'), visible_to='ALL'),
    F('CHOOSE', id='mode', player=R('choice.target'), cases={
      'GIVE': [move(R('choice.revealed'), 'HAND')],
      'SLASH': [use('杀', overrides={'quota_unlimited': True})]})],
    choices=[target(other=True, requires_hand=True), cards('revealed', owner=R('choice.target'), zones=['HAND'])],
    limits=[L(1)])),
 '武威': spec(active([F('LET', name='n', value=X('COUNT', R('choice.cards'))),
    F('LET', name='mine_sum', value=X('SUM', X('CARD_PROPERTY', R('choice.cards'), 'rank'))),
    discard(), F('SELECT_CARDS', choice=cards('theirs', owner=R('choice.target'),
      min=X('MIN', R('local.n'), X('COUNT', X('PLAYER_CARDS', R('choice.target'), ['HAND', 'EQUIPMENT']))),
      max=R('local.n')), player=O),
    F('LET', name='their_sum', value=X('SUM', X('CARD_PROPERTY', R('choice.theirs'), 'rank'))),
    discard(R('choice.theirs')), if_(X('LE', R('local.mine_sum'), R('local.their_sum')),
      [damage(R('choice.target'), nature='THUNDER')])], choices=[target(),
      cards(min=X('ADD', 1, X('COUNTER', O, '武威', 'PHASE', 'BEFORE_CURRENT_ACTIVATION')),
            max=X('ADD', 1, X('COUNTER', O, '武威', 'PHASE', 'BEFORE_CURRENT_ACTIVATION')))], limits=[fenwu()])),
}
EXTRA_RULES['极孙尚香'] = {
 '枭捷': spec(active([F('LET', name='discard_owner', value=X('CARD_PROPERTY', R('choice.cards'), 'owner')),
    F('LET', name='discard_category', value=X('CARD_PROPERTY', R('choice.cards'), 'category')),
    discard(), F('DEFER', node='CARD_USE_END', child=use(R('choice.name'),
       targets=R('choice.targets'), overrides={'quota_unlimited': X('EQ', R('local.discard_owner'), O)}),
    effects=[F('FOR_EACH', collection=R('child.targets'), effects=[modifier('damage_received_bonus', 1,
      player=R('item'))]), if_(X('NE', R('local.discard_category'), '装备牌'),
      [F('DISABLE_SKILL', player=O, skill='枭捷', expires='TURN_END')])])],
    choices=[cards(owner=None, zones=['HAND', 'EQUIPMENT', 'JUDGE'],
      owner_zone_predicate=X('OR', X('EQ', R('material.owner'), O),
        X('IN', R('material.zone'), ['EQUIPMENT', 'JUDGE']))), enum('name', ['杀', '酒'])],
    limits=[fenwu()], duration='TURN_END')),
 '骄豪': spec(active([F('LET', name='my_revealed', value=[]), F('LET', name='their_revealed', value=[]),
    F('REPEAT_UNTIL', max_iterations=None, body=[
      F('SIMULTANEOUS_REVEAL', selections=[{'player': O, 'zone': 'HAND', 'count': 1,
        'exclude': R('local.my_revealed')}, {'player': R('choice.target'), 'zone': 'HAND',
        'count': 1, 'exclude': R('local.their_revealed')}], result='pair'),
      F('LET', name='my_revealed', value=X('SET_UNION', R('local.my_revealed'), [R('local.pair.self')])),
      F('LET', name='their_revealed', value=X('SET_UNION', R('local.their_revealed'), [R('local.pair.other')]))],
      stop_condition=X('OR', X('EQ', X('CARD_PROPERTY', R('local.pair.self'), 'category'),
       X('CARD_PROPERTY', R('local.pair.other'), 'category')), X('EQ', X('COUNT', R('local.my_revealed')),
       X('HAND_COUNT', O)), X('EQ', X('COUNT', R('local.their_revealed')), X('HAND_COUNT', R('choice.target'))))),
    F('LET', name='remaining', value=X('SET_DIFFERENCE', X('PLAYER_CARDS', R('choice.target'), ['HAND']),
      R('local.their_revealed'))), discard(R('local.remaining')),
    move(X('OBTAINABLE', X('SELECT', R('local.remaining'), {'category_not': '基本牌'})), 'HAND')],
    choices=[target(other=True, requires_hand=True, condition=X('LE',
      X('ABS', X('SUB', X('HAND_COUNT', O), X('HAND_COUNT', R('item')))), 3))], limits=[L(1)])),
}
EXTRA_RULES['极赵云'] = {
 '龙翊': spec(*[hook(event, [F('REVEAL', cards=X('TOP_CARDS', R('choice.count')), result='revealed'),
    if_(X('ALL', R('local.revealed'), X('NE', X('CARD_PROPERTY', R('item'), 'suit'),
      X('CARD_PROPERTY', C, 'suit'))), [F('SELECT_CARDS', choice=target(), player=O),
      move(R('local.revealed'), 'HAND', R('choice.target'))]),
    move(X('OBTAINABLE', R('local.revealed'), ['PROCESSING']), 'DISCARD_PILE', None)],
    choices=[choice('count', 'INTEGER', {'min': 0,
      'max': X('CEIL', X('DIV', X('COUNT', X('ALIVE_PLAYERS')), 2))})], limits=[fenwu()])
    for event in ('CARD_USING', 'CARD_PLAYING')]),
 '踏澜': spec(B('RULE_QUERY', [modifier('card_use_overrides',
    {'quota_unlimited': True, 'counts_quota': False}, operation='SET', expires='PERSISTENT',
      predicate=X('HISTORY', 'CARD_GAINED_FROM_DRAW_PILE_DURING_OWNER_PLAY_PHASE', R('query.card'), 'EVENT'))],
    optional=False, property='card_use_overrides', duration='PERSISTENT'),
    hook('CARD_USE_END', [modifier('next_slash_no_response', True, operation='SET',
      consume='NEXT_SLASH_USE')], condition=X('AND', OWN, PLAY, X('CARD_IN', C, ['WEAPON']),
      X('FIRST_EVENT', 'WEAPON_USE', O, 'PHASE')), optional=False, duration='TURN_END')),
 '绝涯': spec(hook('DYING_ENTER', [move(X('PLAYER_CARDS', O, ['HAND']), 'DRAW_PILE', None,
    top=True, order=R('choice.order')), F('RECOVER_TO', target=O, hp=1),
    if_(X('LIVING_SOURCE'), [F('SELECT_CARDS', choice=cards(owner=S), player=O),
      move(R('choice.cards'), 'HAND')]), F('QUEUE_TURN', player=O, after='CURRENT_TURN_END', count=1)],
    condition=HIT, limits=[L(1, 'MATCH')], kind='LIMITED')),
}
EXTRA_RULES['极祝融'] = {
 '象威': spec(hook('PHASE_START_PREPARE', [F('DEFER', node='CARD_USE_END',
    child=use('南蛮入侵', targets=[]), effects=[F('CHOOSE', id='mode', player=O, cases={
      'QUOTA': [modifier('card_quota_unlimited', True, operation='SET',
        targets=X('SET_DIFFERENCE', X('PLAYERS', 'LIVING_OTHER'), R('child.damaged_players')))],
      'DAMAGE': [modifier('next_damage_bonus', 1, consume='NEXT_DAMAGE_CAUSED')]},
      unavailable={'DAMAGE': X('EQ', X('COUNT', R('child.damaged_players')), 0)})])], duration='TURN_END')),
 '炎锋': spec(B('PHASE_ACTIVE_WINDOW', [F('TRANSFORM_CARD', materials={'owner': O,
    'zones': ['HAND', 'EQUIPMENT'], 'count': 1}, outputs=['火杀'],
    targets=R('choice.targets'), validation=['NORMAL_TARGETS', 'NORMAL_DISTANCE', 'NORMAL_QUOTA'],
    attribute_policy={'suit': 'NONE', 'rank': 'UNRESOLVED', 'color': 'MATERIAL_AGREEMENT'},
    on_card_use_end=[if_(X('AND', X('EQ', R('child.damage_total'), 0),
      X('EQ', X('COUNT', R('child.targets')), 1)),
      [F('CHOOSE', id='mode', player=R('child.targets.0'), cases={
        'DAMAGE': [damage(O, source=R('child.targets.0'))],
        'DRAW_NULLIFY': [draw(), modifier('next_slash_nullified', True, operation='SET',
          only_target=R('child.targets.0'), consume='NEXT_SLASH_TO_TARGET')]})])])],
    kind='TRANSFORMATION', limits=[fenwu()], duration='TURN_END')),
}

_zhongxin_cases = {
 'TRADE': [F('SELECT_CARDS', choice=cards(owner=R('choice.target'), name_not=X('CARD_PROPERTY', C, 'name')),
       player=R('choice.target')), move(R('choice.cards'), 'HAND')],
 'COLLECT': [move(X('SELECT', X('PLAYER_CARDS', R('choice.target'), ['HAND']),
       {'name_in': st('zhongxin_names')}), 'HAND')],
 'VULNERABLE': [modifier('damage_received_bonus', 1, player=R('choice.target'))],
 'STRONG': [F('SELECT_CARDS', choice=enum('basic_name', X('AVAILABLE_NAMES', 'BASIC')), player=O),
       F('ADD_STATE', name='zhongxin_names', value=R('choice.basic_name'), operation='ADD_UNIQUE')],
}
EXTRA_RULES['志张角'] = {
 '众信': spec(hook('CARD_USE_END', [move(X('OBTAINABLE', X('CARD_SUBCARDS', C)),
     'HAND', R('choice.target')), F('CHOOSE', id='mode', cases={
       **{k: v for k, v in _zhongxin_cases.items() if k != 'STRONG'},
       'STRONG': [F('STRONG_ATTACK', strong_id='STRONG', options=st('zhongxin_options'),
         option_effects=_zhongxin_cases, order='DECLARED_OPTION_ORDER',
         delete_after_resolution={'player': O, 'count': 1, 'exclude': ['STRONG']},
         remaining_options_state='zhongxin_options', expires='MATCH_END')]}),
     F('ADD_STATE', name='zhongxin_turn_options', value=R('choice.mode'), scope='TURN', operation='ADD_UNIQUE')],
    condition=X('AND', OWN, X('NOT', X('CARD_IN', C, ['EQUIPMENT']))),
    choices=[target(other=True), enum('mode', st('zhongxin_options'),
      exclude=st('zhongxin_turn_options'),
      unavailable={'STRONG': X('LE', X('COUNT', st('zhongxin_options')), 2)})],
    limits=[L(1, 'TURN', ['owner', 'skill_id', 'event.card.name'])], duration='TURN_END'),
    states={'zhongxin_names': {'initial': [], 'scope': 'MATCH'},
      'zhongxin_options': {'initial': ['TRADE', 'COLLECT', 'VULNERABLE', 'STRONG'], 'scope': 'MATCH'},
      'zhongxin_turn_options': {'initial': [], 'scope': 'TURN'}},
    dependencies=['QIANGGONG_OTHER_OPTION_TURN_USAGE_INTERACTION_NOT_SPECIFIED']),
 '天启': spec(active([F('LET', name='stored', value=X('SELECT',
    X('PLAYER_CARDS', R('choice.target'), ['HAND']), {'name_in': X('USED_NAMES', 'ALL', 'TURN')})),
    F('LET', name='all_hand', value=X('EQ', X('COUNT', R('local.stored')), X('HAND_COUNT', R('choice.target')))),
    move(R('local.stored'), 'SPECIAL_ZONE', R('choice.target'), special='天启'),
    F('SUBSCRIBE', node='AFTER_DAMAGE', condition=X('EQ', T, R('choice.target')),
      effects=[move(X('OBTAINABLE', R('local.stored'), ['SPECIAL_ZONE']), 'HAND', R('choice.target'))],
      expires='UNTIL_DAMAGE', consume='FIRST_MATCHING_EVENT'),
    if_(X('OR', R('local.all_hand'), X('GT', X('COUNT', X('SELECT', R('local.stored'),
      {'name_in': st('zhongxin_names')})), 0)), [F('CHOOSE', id='refill', player=O, optional=True,
      cases={True: [draw(X('MAX', 0, X('SUB', X('MAX_HP', R('choice.target')),
        X('HAND_COUNT', R('choice.target')))), R('choice.target'))], False: []})])],
    choices=[target()], limits=[L(1)], duration='UNTIL_DAMAGE')),
}
EXTRA_RULES['志孙权'] = {
 '承帆': spec(hook('DRAW_MODIFY', [F('EVENT_ADD', field='count', value=1),
    F('REPLACE_PHASE_DRAW', player=O, gain={'zones': ['DRAW_PILE', 'DISCARD_PILE'],
      'count': R('event.payload.count'), 'selector': {'rank_min': 10, 'rank_max': st('chengfan_upper')},
      'on_shortage': 'GAIN_AVAILABLE'})], condition=X('AND', HIT,
        X('EQ', X('EVENT_REASON'), 'phase_draw')), optional=False),
    B('RULE_QUERY', [modifier('card_use_overrides', {'quota_unlimited': True, 'counts_quota': False},
      operation='SET', expires='PERSISTENT', predicate=X('OR', X('LT', R('query.card.rank'), 10),
        X('GT', R('query.card.rank'), st('chengfan_upper'))))], optional=False,
      property='card_use_overrides', duration='PERSISTENT'),
    states={'chengfan_upper': {'initial': 11, 'scope': 'MATCH'}}),
 '镇舷': spec(active([F('LET', name='previous_rank', value=X('LAST_RECAST_RANK', O, 'TURN')),
    F('LET', name='rank', value=X('CARD_PROPERTY', R('choice.cards'), 'rank')),
    F('RECAST', cards=R('choice.cards')), if_(X('EQ',
      X('ABS', X('SUB', R('local.rank'), R('local.previous_rank'))), 1),
      [F('CHOOSE', id='mode', cases={'MOVE': [F('SELECT_CARDS', choice=cards('field',
        owner=None, zones=['EQUIPMENT', 'JUDGE'], owner_not=O), player=O),
        F('MOVE_FIELD_CARD', cards=R('choice.field'), player=O,
          destination='CORRESPONDING_ZONE', validation='NORMAL_EQUIPMENT_OR_JUDGE_PLACEMENT')],
        'EXTRA_USE': [F('ADD_STATE', name='zhenxian_phase_limit', value=1, scope='PHASE')]})])],
    choices=[cards(min=1, max=1, rank_not_in=X('HISTORY', 'ZHENXIAN_RECAST_RANKS', O, 'PHASE'))],
    limits=[L(st('zhenxian_phase_limit'))]),
    states={'zhenxian_phase_limit': {'initial': 3, 'scope': 'PHASE'}}),
 '犁海': spec(hook('PHASE_END_PLAY', [F('ADD_STATE', name='chengfan_upper', value=1),
    modifier('phase_draw_count', 1, expires='MATCH_END'),
    F('REPLACE_PHASE', player=O, phase='DISCARD', replacement='DRAW', occurrence='NEXT')],
    condition=X('AND', OWN, X('GE', X('EQUIPMENT_COUNT', O),
      X('MAX', X('EQUIPMENT_COUNT', X('ALIVE_PLAYERS')))),
      grown('犁海', X('GE', X('HISTORY', 'CHENGFAN_OUTSIDE_INTERVAL_USES', O, 'MATCH'), 4))),
    limits=[L(2, 'MATCH')], optional=False)),
}
_luchou = [F('LET', name='x', value=X('COUNTER', O, '勠仇', 'ROUND', 'INCLUDING_CURRENT_ACTIVATION')),
    F('CHOOSE', id='mode', cases={
      'CHAIN': [F('SET_CHAIN', player=O, value=True), F('SELECT_CARDS', choice=target('others',
        other=True, min=0, max=R('local.x')), player=O), F('FOR_EACH', collection=R('choice.others'),
          effects=[F('SET_CHAIN', player=R('item'), value=True)])],
      'DRAW': [draw(X('ADD', R('local.x'), 1)), F('FOR_EACH',
        collection=X('PLAYERS', {'living': True, 'chained': True, 'exclude': [O]}),
        effects=[draw(X('ADD', R('local.x'), 1), R('item'))])],
      'REPEAT_SLASH': [modifier('next_slash_extra_resolutions', R('local.x'), operation='SET',
         expires='NEXT_MATCHING_EVENT', stack='REPLACE_NOT_ADD', consume='NEXT_SLASH_USE')]})]
EXTRA_RULES['志徐氏'] = {
 '勠仇': spec(hook('AFTER_DAMAGE', _luchou, condition=HIT,
    choices=[enum('mode', ['CHAIN', 'DRAW', 'REPEAT_SLASH'])],
    limits=[L(1, 'ROUND', ['owner', 'skill_id', 'choice.mode'])]),
    active(_luchou, condition=st('luchou_active_unlocked'),
      choices=[enum('mode', ['CHAIN', 'DRAW', 'REPEAT_SLASH'])], limits=[L(1),
        L(1, 'ROUND', ['owner', 'skill_id', 'choice.mode'])]),
    states={'luchou_active_unlocked': {'initial': False, 'scope': 'MATCH'}}),
 '誓诛': spec(*[hook(event, [F('RECOVER', target=O, amount=1),
    F('CHOOSE', id='upgrade', cases={'ACTIVE_WINDOW': [state('luchou_active_unlocked', True)],
      'EXTRA_TARGET': [modifier('slash_extra_target_count', 1, expires='MATCH_END')]}),
    F('ADD_STATE', name='shizhu_upgrades', value=R('choice.upgrade'), operation='ADD_UNIQUE')],
    condition=X('AND', condition, grown('誓诛', X('GE', X('MATCH_DAMAGE', O, 'DEALT'), 3))),
    choices=[enum('upgrade', ['ACTIVE_WINDOW', 'EXTRA_TARGET'], exclude=st('shizhu_upgrades'))],
    limits=[L(2, 'MATCH')], optional=False)
    for event, condition in [('PHASE_START_PREPARE', X('AND', OWN, X('GT', X('LOST_HP', O), 0))),
                             ('DYING_ENTER', HIT)]],
    states={'shizhu_upgrades': {'initial': [], 'scope': 'MATCH'}}),
}

MECHANISMS = {
 '极曹操': ['ZHULU'], '极曹丕': ['ZHULU'], '极董卓': ['ZHULU'],
 '极刘备': ['ZHULU'], '极孙权': ['ZHULU'], '极袁绍': ['ZHULU'],
 '极典韦': ['FENWU'], '极关羽': ['FENWU'], '极孙尚香': ['FENWU'],
 '极赵云': ['FENWU'], '极祝融': ['FENWU'], '志张角': ['QIANGGONG'],
 '志孙权': ['CHENGQI_JINXUE'], '志徐氏': ['CHENGQI_JINXUE'],
}
for _name, _skills in EXTRA_RULES.items():
    for _skill in _skills.values():
        _skill['mechanisms'] = MECHANISMS[_name]
