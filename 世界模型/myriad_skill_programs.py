"""万象·庞德公：评才 / 隐世。

评才的多分支只声明“分支 + 目标数量 + 受控效果”，执行、合法性校验和
“本局已执行过”记录都由 myriad_mechanisms 完成。隐世只声明阶段档案之外的
目标限制；阶段结构写在档案的 phase_profile 里。
"""


def ref(path):
    return {'ref': path}


def expr(op, *args):
    return {'op': op, 'args': list(args)}


OWNER = ref('owner')

PINGCAI = {
    'active': True,
    'limit': 1,
    'limit_scope': 'PHASE',
    'target': {'min': 0, 'max': 3},
    'mode_choice': {
        'state_key': 'used_modes',
        'modes': [
            {'mode': '卧龙', 'targets': {'min': 1, 'max': 1}},
            {'mode': '凤雏', 'targets': {'min': 1, 'max': 3}},
            {'mode': '水镜', 'targets': {'min': 0, 'max': 0}, 'equipment_move': True},
            {'mode': '玄剑', 'targets': {'min': 1, 'max': 1}},
        ],
    },
    'mode_effects': {
        '卧龙': [{'op': 'DAMAGE', 'source': OWNER, 'target': expr('TARGET_AT', 0),
                  'amount': 1, 'nature': 'FIRE'}],
        '凤雏': [{'op': 'CHAIN_TARGETS', 'targets': ref('args.targets')}],
        '水镜': [{'op': 'MOVE_EQUIPMENT', 'equipment': ref('args.equipment'),
                  'destination': ref('args.destination')}],
        '玄剑': [{'op': 'DRAW', 'player': expr('TARGET_AT', 0), 'count': 1},
                 {'op': 'RECOVER', 'target': expr('TARGET_AT', 0), 'amount': 1}],
    },
    'effects': [{'op': 'EXECUTE_DECLARED_MODE'}],
    'listeners': [{
        'stage': 'PHASE_END_PLAY',
        'optional': True,
        'when': expr('AND', expr('EQ', ref('world.turn_state.actor'), OWNER),
                     expr('MODE_UNUSED_EXISTS')),
        'effects': [{'op': 'EXECUTE_DECLARED_MODE'}],
    }],
    'initial_state': {'used_modes': []},
}

YINSHI = {
    'kernel_constraints': {'delayed_trick_target_prohibited': True},
    'queries': [{'property': 'delayed_trick_target_prohibited', 'value': True}],
}

PROGRAMS = {
    'myriad.pangdegong.pingcai': PINGCAI,
    'myriad.pangdegong.yinshi': YINSHI,
    # 锁定技：使用杀无距离限制且出牌阶段杀次数+1；本阶段第一张杀不可响应，第二张杀伤害+1。
    'myriad.wuban.jintao': {
        'listeners': [
            {'stage': 'CARD_USE_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [{'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                                            {'op': 'USED_CARD_IS_SLASH'}]},
             'effects': [{'op': 'JINTAO_COUNT'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [{'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                                            {'op': 'USED_CARD_IS_SLASH'}]},
             'effects': [{'op': 'JINTAO_STRIKE'}]},
        ],
        'queries': [{'property': 'slash_distance_unlimited', 'value': True},
                    {'property': 'slash_limit', 'operation': 'ADD', 'value': 1}],
    },
    # 你的回合内，每当你使用一张与上一张颜色不同的牌时，摸一张牌。
    'myriad.liuzan.fenyin': {
        'listeners': [{'stage': 'CARD_USE_END', 'optional': False,
                       'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                       'effects': [{'op': 'FENYIN_COLOR_DRAW'}]}],
    },
    # 摸牌阶段，可以多摸 X+1 张牌（X 为装备区牌数的一半，向下取整）。
    'myriad.lingcao.dujin': {
        'stage': 'PHASE_START_DRAW', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'},
                     'count': {'op': 'ADD', 'args': [
                         {'op': 'DIV', 'args': [
                             {'op': 'EQUIPMENT_COUNT', 'args': [{'ref': 'owner'}]}, 2]}, 1]}}],
    },
}
