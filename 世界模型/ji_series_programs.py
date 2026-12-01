"""极/志系列武将技能程序。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

NAME = ref('event.payload.card_view.name')
CATEGORY = ref('event.payload.card_view.category')
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 荀攸 帷谟：游戏开始时摸游戏人数张牌（至多3），并将等量手牌置于武将牌上
    # 称为“帷谟”；当帷谟牌或手牌数变化后若二者数量相同，摸一张（回合2/轮4限）
    # 或（回合内）获得一张帷谟牌。
    'ji.xunyou.weimo': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WEIMO_ARM'}]},
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WEIMO_INIT'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WEIMO_WATCH'}]},
        ],
    },
    # 荀攸 览策：出牌阶段限一次，将至多两张牌置为“帷谟”，然后可视为使用一张
    # 普通锦囊牌。
    'ji.xunyou.lance': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'LANCE'}],
    },
}
