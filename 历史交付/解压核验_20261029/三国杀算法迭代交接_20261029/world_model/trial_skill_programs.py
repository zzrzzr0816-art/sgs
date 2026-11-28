"""Source-reviewed programs for the fixed V01 roster; no runtime dispatch by name."""


def ref(path):
    return {'ref': path}


def ex(op, *args):
    return {'op': op, 'args': list(args)}


OWNER = ref('owner')
BONUS = ex('ADD', ex('GE', ex('HAND_COUNT', OWNER), 2),
           ex('GE', ex('HP', OWNER), 2),
           ex('GE', ex('EQUIPMENT_COUNT', OWNER), 1))

PROGRAMS = {
    'trial.mou_zhouyu.fanjian': {
        'active': True, 'requires_hand': True, 'target': {'other': True},
        'limit': ex('ADD', 1, ex('MARK', OWNER, '英姿_反间次数', 'limited.谋周瑜.skill_1')),
        'limit_scope': 'TURN',
        'effects': [{'op': 'DRAW_REVEAL_TRANSFER', 'draw_count': 1,
                     'reveal_count': 2, 'include_drawn': True,
                     'target': ref('args.target'), 'old_card_lose_hp': 1}],
    },
    'trial.mou_zhouyu.yingzi': {
        'stage': 'DRAW_MODIFY', 'optional': False,
        'when': ex('AND', ex('EQ', ref('event.target'), OWNER),
                   ex('EQ', ref('world.turn_state.actor'), OWNER),
                   ex('EQ', ref('world.phase_state.phase'), 'DRAW'),
                   ex('EQ', ref('event.payload.reason'), 'phase_draw'),
                   ex('EQ', ex('MARK', OWNER, '英姿_已触发'), 0)),
        'effects': [
            {'op': 'SET_MARK', 'mark': '英姿_项数', 'player': OWNER,
             'scope': 'TURN', 'value': BONUS},
            {'op': 'SET_MARK', 'mark': '英姿_已触发', 'player': OWNER,
             'scope': 'TURN', 'value': 1},
            {'op': 'SET_MARK', 'mark': '英姿_反间次数', 'player': OWNER,
             'scope': 'TURN', 'value': ex('MARK', OWNER, '英姿_项数')},
            {'op': 'MODIFIER', 'property': 'hand_limit', 'operation': 'ADD',
             'value': ex('MARK', OWNER, '英姿_项数'), 'player': OWNER,
             'expires': 'TURN_END'},
            {'op': 'EVENT_ADD', 'field': 'count',
             'value': ex('MARK', OWNER, '英姿_项数')},
        ],
    },
}
