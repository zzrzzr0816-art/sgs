"""极/志系列武将技能程序。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

NAME = ref('event.payload.card_view.name')
CATEGORY = ref('event.payload.card_view.category')
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 辛宪英 言正：摸牌阶段可改为与一名其他角色各摸三张；直到你的下回合开始，
    # 你或其下次造成伤害后，弃置伤害来源区域内一张牌。
    'ji.xinxianying.yanzheng': {
        'listeners': [
            {'stage': 'DRAW_MODIFY', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('EQ', {'ref': 'event.payload.reason'},
                               'phase_draw')),
             'effects': [{'op': 'YANZHENG'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'YANZHENG_DAMAGE'}]},
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', {'ref': 'world.turn_state.actor'}, OWNER),
             'effects': [{'op': 'YANZHENG_RESET'}]},
        ],
    },
    # 辛宪英 高节：出牌阶段开始时，可重铸区域内点数最大/最小各一张牌，
    # 令一名角色摸两张或回复1点；本回合不能对体力低于你的角色使用该区间牌。
    'ji.xinxianying.gaojie': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'GAOJIE'}],
        'queries': [{'property': 'use_against_prohibited',
                     'value': {'op': 'GAOJIE_PROHIBITED'}}],
    },

    # 张春华 绝决：锁定技，任意角色回合结束时，若你本回合失去过所有手牌，
    # 令一名角色失去1点体力。
    'ji.zhangchunhua.juejue': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'JUEJUE_WATCH'}]},
            {'stage': 'TURN_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'JUEJUE_RESOLVE'}]},
        ],
    },
    # 张春华 情逝：每回合限两次，你对其他角色或其对您使用牌且目标唯一时，
    # 弃置你与其各X张牌（不足全弃）；若该牌造成伤害，你摸X张。
    'ji.zhangchunhua.qingshi': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'limit': 2, 'limit_scope': 'TURN',
             'when': expr('QINGSHI_READY'),
             'effects': [{'op': 'QINGSHI'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'QINGSHI_DRAW'}]},
        ],
    },
    # 张春华 清绝：限定技，进入濒死时回复体力至1点并跳过下个摸牌阶段。
    'ji.zhangchunhua.qingjue': {
        'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': True,
             'persistent_rule': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'JCH_QINGJUE'}]},
            {'stage': 'PHASE_START_DRAW', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'JCH_QINGJUE_SKIP'}]},
        ],
    },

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
