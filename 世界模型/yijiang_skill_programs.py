"""一将成名系列技能程序（按小程序官方原文编写；含机制词说明）。

程序只描述技能的结构化规则，不含任何策略/评分。
"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

NAME = ref('event.payload.card_view.name')
COLOR = ref('event.payload.card_view.color')
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 公孙瓒 义从：锁定技，若你的体力值不小于2，你计算与其他角色的距离-1；
    # 若你的体力值不大于2，其他角色计算与你的距离+1。
    'annual.gongsunzan.yicong': {
        'queries': [
            {'property': 'distance', 'operation': 'ADD', 'value': -1,
             'when': expr('GE', expr('HP', OWNER), 2)},
        ],
        'distance_rules': [
            {'incoming': True, 'value': 1,
             'when': expr('LE', expr('HP', OWNER), 2)},
        ],
    },
    # 步练师 安恤（一将基础版）：出牌阶段限一次，选择两名手牌数不同的其他角色，
    # 手牌多者交给少者一张手牌；若两者手牌数相等，你摸一张牌或回复1点体力。
    'annual.bulianshi.anxu': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'min': 2, 'max': 2, 'other': True},
        'effects': [{'op': 'ANXU_BASE'}],
    },
    # 李儒 绝策（一将基础版）：结束阶段，可以对一名没有手牌的其他角色造成1点伤害。
    'annual.liru.juece': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('AND', expr('EQ', SOURCE, OWNER),
                     expr('ANY_OTHER_NO_HAND')),
        'effects': [{'op': 'JUECE_BASE'}],
    },
    # 李儒 灭计（一将基础版）：出牌阶段限一次，将一张黑色锦囊牌置于牌堆顶并选择
    # 一名其他角色；该角色弃置一张锦囊牌，或依次弃置两张非锦囊牌（不足则只需弃1张）。
    'annual.liru.miejie': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'MIEJI_BASE'}],
    },
    # 公孙瓒 趫猛：当你使用黑色【杀】指定一名角色为目标后，你可以弃置其一张牌，
    # 然后若此牌为装备牌，你获得之。
    'annual.gongsunzan.qiaomeng': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': expr('AND',
                          expr('EQ', SOURCE, OWNER),
                          expr('IN', NAME, SLASH),
                          expr('EQ', COLOR, 'black'),
                          expr('NE', TARGET, OWNER),
                          expr('GT', expr('OWN_CARD_COUNT', TARGET), 0)),
             'effects': [{'op': 'QIAOMENG'}]},
        ],
    },
}
