"""万象·艮 技能程序（结构化 Skill IR）。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

NAME = ref('event.payload.card_view.name')
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 朱灵 战意：出牌阶段限一次，弃一张牌并失去1点体力，按牌种类获得直到
    # 出牌阶段结束的效果（基本牌转化/锦囊无距离免响应/装备牌拆牌获得）。
    'myriad.zhuling.zhanyi': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'effects': [{'op': 'ZHANYI'}],
        'queries': [
            {'property': 'trick_distance_unlimited', 'value': True,
             'when': expr('ZHANYI_TRICK')},
        ],
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('EQ', {'ref': 'event.payload.card_view.category'},
                               '基本牌'),
                          expr('ZHANYI_MODE_BASIC')),
             'effects': [{'op': 'EVENT_ADD', 'field': 'amount', 'value': 1}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('IN', NAME, SLASH),
                          expr('ZHANYI_EQUIP_MODE')),
             'effects': [{'op': 'ZHANYI_EQUIP'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('EQ', {'ref': 'event.payload.card_view.category'},
                               '锦囊牌'),
                          expr('ZHANYI_TRICK')),
             'effects': [{'op': 'ZHANYI_NORESPONSE'}]},
        ],
    },

    # 吕凯 图南：出牌阶段限一次，令一名其他角色观看牌堆顶一张，然后其选择
    # 使用此牌（无距离限制）或将其当作普通【杀】使用。
    'myriad.lvkay.tunan': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'TUNAN'}],
    },
    # 吕凯 闭境：结束阶段，可将至多两张手牌标记为“闭境”；回合外失去闭境牌
    # 时当前回合角色弃牌阶段须弃两张牌；你的准备阶段重铸手牌中的闭境牌。
    'myriad.lvkay.bijing': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'BIJING_MARK'}],
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'BIJING_LOSS'}]},
            {'stage': 'PHASE_START_DISCARD', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'BIJING_DISCARD'}]},
            {'stage': 'PHASE_START_PREPARE', 'optional': False,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('GT', {'op': 'HAND_COUNT',
                                      'args': [{'ref': 'owner'}]}, -1)),
             'effects': [{'op': 'BIJING_REFORGE'}]},
        ],
    },

    # 李遗 教化：出牌阶段限两次，令一名角色随机获得一张你指定类型且未被
    # “教化”记录的牌；三种类型都记录过则清除记录。
    'myriad.liyi.jiaohua': {
        'active': True, 'limit': 2, 'limit_scope': 'PHASE',
        'target': {'living': True},
        'effects': [{'op': 'JIAOHUA'}],
    },

    # 司马昭 怠攻：每回合限一次，受到伤害时展示手牌，令来源交一张你没有花色的牌，
    # 或防止此伤害。
    'myriad.simazhao.daigong': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': True,
             'limit': 1, 'limit_scope': 'TURN',
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'DAIGONG'}]},
        ],
    },
    # 司马昭 昭心：出牌阶段限一次，将任意张牌置于武将牌上称为“望”（<=3）并摸等量；
    # 你和你攻击范围内角色摸牌阶段结束后，其可获得一张“望”，然后你可以对其造成1点伤害。
    'myriad.simazhao.zhaoxin': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1,
                  'max': 'AVAILABLE'},
        'effects': [{'op': 'ZHAOXIN_PLACE'}],
        'listeners': [
            {'stage': 'DRAW_END', 'optional': False, 'persistent_rule': True,
             'when': expr('ZHAOXIN_TRIGGER'),
             'effects': [{'op': 'ZHAOXIN_GAIN'}]},
        ],
    },
    # 张济 掠命：出牌阶段限一次，令装备少于你的角色选点数，判定相同造成2点伤害，
    # 否则随机获得其一张牌。
    'myriad.zhangji.lueding': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'LUEDING'}, {'op': 'LUEDING_COUNT'}],
    },
    # 张济 屯军：限定技，令一名角色随机使用牌堆中X张不同类型的装备牌
    # （X为发动掠命的次数）。
    'myriad.zhangji.tujun': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'target': {'living': True},
        'effects': [{'op': 'TUJUN'}],
    },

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
