"""万象·震 技能程序（结构化 Skill IR）。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

NAME = ref('event.payload.card_view.name')
CATEGORY = ref('event.payload.card_view.category')
NATURE = ref('event.payload.nature')
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 孙茹 影箭：准备阶段，可以视为使用一张无距离限制的【杀】。
    'myriad.sunru.yingjian': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'YINGJIAN'}],
    },
    # 孙茹 释衅：锁定技，受到火焰伤害时防止之。
    'myriad.sunru.shixin': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': False,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('EQ', NATURE, 'FIRE')),
             'effects': [{'op': 'SHIXIN_PREVENT'}]},
        ],
    },
    # 麹义 伏骑：锁定技，与你距离为1的其他角色不能响应你使用的【杀】或普通锦囊。
    'myriad.quyi.fuqi': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('NE', TARGET, OWNER),
                          expr('DISTANCE_LE', OWNER, TARGET, 1),
                          expr('OR', expr('IN', NAME, SLASH),
                               expr('EQ', CATEGORY, '锦囊牌'))),
             'effects': [{'op': 'TARGET_FLAG', 'field': 'no_response',
                          'value': True}]},
        ],
    },
    # 麹义 骄恣：锁定技，造成或受到伤害时若手牌数为全场唯一最多，此伤害+1。
    'myriad.quyi.jiaozi': {
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('UNIQUE_MAX_HAND')),
             'effects': [{'op': 'EVENT_ADD', 'field': 'amount', 'value': 1}]},
            {'stage': 'DAMAGE_RECEIVING', 'optional': False,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('UNIQUE_MAX_HAND')),
             'effects': [{'op': 'EVENT_ADD', 'field': 'amount', 'value': 1}]},
        ],
    },
}
