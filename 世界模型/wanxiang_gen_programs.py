"""万象·艮 技能程序（结构化 Skill IR）。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

PROGRAMS = {
    # 星徐晃 治严：出牌阶段限一次，将手牌摸至体力上限；本阶段不能对其他角色使用牌。
    'myriad.xingxuhuang.zhiyan': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'ZHIYAN_XU'}],
        'queries': [{'property': 'use_against_prohibited',
                     'value': {'op': 'ZHIYAN_TARGETS'}}],
    },
    # 星徐晃 解围：出牌阶段限一次，将X张手牌交给一名其他角色（X=手牌数-体力）。
    'myriad.xingxuhuang.jiewei': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'JIEWEI'}],
    },
    # 吕岱 勤国：回合内使用装备牌后，视为使用普通【杀】（不计次数）；
    # 装备区牌数变化后等于体力值，回复1点体力。
    'myriad.lvdai.qinguo': {
        'listeners': [
            {'stage': 'AFTER_EQUIP', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('EQ', {'ref': 'world.turn_state.actor'}, OWNER)),
             'effects': [{'op': 'QINGUO_SLASH'}]},
            {'stage': 'AFTER_EQUIP', 'optional': False,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'QINGUO_HEAL'}]},
        ],
    },

    # 周鲂 断发：出牌阶段，可以弃置任意张黑色牌并摸等量牌
    # （每阶段弃置总数不得超过体力上限）。
    'myriad.zhoufang.duanfa': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1,
                  'max': 'AVAILABLE', 'color': 'black'},
        'effects': [{'op': 'DUANFA'}],
    },
    # 周鲂 诱敌：结束阶段，令一名其他角色弃置你一张手牌；
    # 非黑色你摸一张，非杀你获得其一张牌。
    'myriad.zhoufang.youdi': {
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'YOUDI'}]},
        ],
    },
}
