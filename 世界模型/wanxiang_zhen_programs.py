"""万象·震 技能程序（结构化 Skill IR）。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

NAME = ref('event.payload.card_view.name')
CATEGORY = ref('event.payload.card_view.category')
NATURE = ref('event.payload.nature')
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 夏侯霸 豹变：锁定技，按体力值获得困奋/挑衅/咆哮/神速。
    'myriad.xiahouba.baobian': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'BAOBIAN_SYNC'}]},
            {'stage': 'HP_CHANGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'BAOBIAN_SYNC'}]},
            {'stage': 'MAX_HP_CHANGED', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'BAOBIAN_SYNC'}]},
        ],
    },
    # 夏侯霸 困奋：结束阶段，可以失去1点体力然后摸两张牌。
    'myriad.xiahouba.kunfen': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'KUNFEN'}],
    },
    # 夏侯霸 挑衅：出牌阶段限一次，令一名其他角色对你使用杀，否则弃其一张牌。
    'myriad.xiahouba.tiaoxin': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'TIAOXIN'}],
    },
    # 夏侯霸 咆哮：锁定技，使用杀无次数限制；本阶段使用过杀后无距离限制。
    'myriad.xiahouba.paoxiao': {
        'queries': [{'property': 'slash_limit', 'operation': 'SET', 'value': None},
                    {'property': 'slash_distance_unlimited', 'value': True}],
    },
    # 夏侯霸 神速：选项1跳过判定和摸牌阶段，选项2跳过出牌阶段；
    # 每选择一项视为使用一张无视距离和防具的【杀】。
    'myriad.xiahouba.shensu': {
        'listeners': [
            {'stage': 'PHASE_START_JUDGE', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'SHENSU_STAGE1'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'SHENSU_STAGE2'}]},
        ],
    },

    # 审配 守邺：每回合限一次，成为其他角色使用牌的唯一目标后，与其猜拳；
    # 若赢，此牌对你无效，且此牌进入弃牌堆时改为由你获得。
    'myriad.shenpei.shouye': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'limit': 1, 'limit_scope': 'TURN',
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('NE', SOURCE, OWNER)),
             'effects': [{'op': 'SHOUYE'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'SHOUYE_GAIN'}]},
        ],
    },
    # 审配 烈直：准备阶段，可选择至多两名其他角色，依次弃置其区域内一张牌。
    'myriad.shenpei.liezhi': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'LIEZHI'}],
    },

    # 阚泽 下书：出牌阶段开始时，将所有手牌交给一名其他角色；其亮出任意数量
    # 手牌，你选择获得亮出的或未亮出的手牌。
    'myriad.kanze.xianshu': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'XIANSHU'}],
    },
    # 阚泽 宽释：结束阶段，选择一名角色；直到你的下回合开始，其非本回合
    # 第一次受到的伤害被防止。
    'myriad.kanze.kuanshi': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'KUANSHI_START'}],
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': False,
             'persistent_rule': True,
             'when': expr('KUANSHI_WARD'),
             'effects': [{'op': 'KUANSHI_PREVENT'}]},
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'KUANSHI_TICK'}]},
        ],
    },

    # 戏志才 天妒：当你的判定牌生效后，可以获得此牌（复用标准程序）。
    'myriad.xizhicai.tiandu': {
        'stage': 'JUDGMENT_RESULT', 'optional': True,
        'when': expr('EQ', TARGET, OWNER),
        'effects': [{'op': 'GAIN_JUDGMENT',
                     'player': {'ref': 'owner'}}],
    },
    # 戏志才 先辅：锁定技，游戏开始时选择一名其他角色；其受伤后你受等量
    # 无来源伤害，其回复后你回复等量体力。
    'myriad.xizhicai.xianfu': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'XIANFU_CHOOSE'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('XIANFU_BOUND'),
             'effects': [{'op': 'XIANFU_DAMAGE'}]},
            {'stage': 'AFTER_RECOVER', 'optional': False,
             'persistent_rule': True,
             'when': expr('XIANFU_BOUND'),
             'effects': [{'op': 'XIANFU_RECOVER'}]},
        ],
    },
    # 戏志才 筹策：受到一点伤害后，可以判定；黑色弃一名角色一张牌，
    # 红色令一名角色摸牌（先辅角色摸2）。
    'myriad.xizhicai.chouce': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'CHOUCE'}]},
        ],
    },
    # 刘协 天命：成为【杀】的目标后，可以弃两张牌摸两张；体力唯一最大的
    # 其他角色也可以如此做。
    'myriad.liuxie.tianming': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('IN', NAME, SLASH)),
             'effects': [{'op': 'TIANMING'}]},
        ],
    },
    # 刘协 密诏：出牌阶段限一次，将所有手牌交给一名其他角色，令其与你选择
    # 的另一名其他角色拼点，赢家视为对没赢的角色使用一张【杀】。
    'myriad.liuxie.mizhao': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'MIZHAO'}],
    },

    # 刘焉 图射：使用非装备牌指定目标后，若没有基本牌，可以摸X张（X=目标数）。
    'myriad.liuyan.tuse': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('NE', CATEGORY, '装备牌'),
                          expr('NO_BASIC_HAND')),
             'effects': [{'op': 'TUSE'}]},
        ],
    },
    # 刘焉 立牧：出牌阶段，可以将一张方块牌当【乐不思蜀】对自己使用并回复1点体力；
    # 判定区有牌时，对其他角色使用牌无次数和距离限制。
    'myriad.liuyan.limu': {
        'active': True,
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1, 'suit': 'diamond'},
        'effects': [{'op': 'LIMU'}],
        'queries': [
            {'property': 'slash_limit', 'value': None,
             'when': expr('LIMU_READY')},
            {'property': 'slash_distance_unlimited', 'value': True,
             'when': expr('LIMU_READY')},
            {'property': 'trick_distance_unlimited', 'value': True,
             'when': expr('LIMU_READY')},
        ],
    },
    # 张翼 执义：锁定技，若本回合使用/打出过基本牌，结束阶段选择视为使用
    # 其中一张基本牌，或摸一张牌。
    'myriad.zhangyi.zhiyi': {
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'ZHIYI_TRACK'}]},
            {'stage': 'PLAY_FINISHED', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'ZHIYI_TRACK'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('ZHIYI_READY')),
             'effects': [{'op': 'ZHIYI_FINISH'}]},
        ],
    },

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
