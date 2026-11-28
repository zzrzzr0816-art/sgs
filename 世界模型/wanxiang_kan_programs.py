"""万象·坎 武将可执行 Skill IR。程序只描述时机、条件、费用、目标与效果原语。"""

OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}


def eq(left, right):
    return {'op': 'EQ', 'args': [left, right]}


PROGRAMS = {
    # 严畯 观潮：出牌阶段开始时选定本阶段使用牌点数严格递增/递减，成立则摸一张。
    'myriad.yanjun.guanchao': {
        'stage': 'PHASE_START_PLAY',
        'optional': True,
        'when': eq(SOURCE, OWNER),
        'effects': [{'op': 'GUANCHAO_CHOOSE'}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'GUANCHAO_ACTIVE', 'args': [OWNER]},
             'effects': [{'op': 'GUANCHAO_TRACK'}]},
        ],
    },
    # 严畯 逊贤：其他角色回合内你使用或打出的牌进入弃牌堆时，可交给手牌更多的角色。
    'myriad.yanjun.xunxian': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'limit': 1, 'limit_scope': 'TURN',
             'when': {'op': 'XUNXIAN_READY', 'args': [OWNER]},
             'effects': [{'op': 'XUNXIAN_GIVE'}]},
        ],
    },
    # 刘繇 戡难：出牌阶段与未拼点过的角色拼点，赢者下一张杀伤害基数+1（至多+5）。
    'myriad.liuyao.kannan': {
        'active': True,
        'target': {'other': True, 'requires_hand': True},
        'effects': [{'op': 'KANNAN'}],
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'KANNAN_BONUS_READY', 'args': [OWNER]},
             'effects': [{'op': 'KANNAN_APPLY'}]},
        ],
    },
    # 徐荣 凶镬：获得3个暴戾；出牌阶段可给出一枚；对持有者伤害+1；
    # 持有者出牌阶段开始时移除一枚并随机执行一项。
    'myriad.xurong.xionghuo': {
        'active': True,
        'target': {'other': True, 'without_mark': '暴戾'},
        'condition': {'op': 'XIONGHUO_READY', 'args': [OWNER]},
        'effects': [{'op': 'XIONGHUO_GIVE'}],
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'when': {'op': 'ALWAYS', 'args': []},
             'effects': [{'op': 'XIONGHUO_INIT'}]},
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'XIONGHUO_DAMAGE_READY', 'args': [OWNER]},
             'effects': [{'op': 'XIONGHUO_DAMAGE'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': False,
             'when': {'op': 'XIONGHUO_MARKED_PLAY', 'args': [OWNER]},
             'effects': [{'op': 'XIONGHUO_RESOLVE'}]},
        ],
    },
    # 徐荣 杀绝：锁定技，其他角色濒死时补一枚暴戾；需多张桃酒时获得致伤牌。
    'myriad.xurong.shajue': {
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': False,
             'when': {'op': 'SHAJUE_READY', 'args': [OWNER]},
             'effects': [{'op': 'SHAJUE'}]},
        ],
    },
    # 曹昂 慷忾：一名角色成为杀的目标后，若距离1以内，可摸一张并交给其一张，
    # 装备牌可由其使用。
    'myriad.caogang.kangkai': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'KANGKAI_READY', 'args': [OWNER]},
             'effects': [{'op': 'KANGKAI'}]},
        ],
    },
    # 杨修 啖酪：出牌阶段限一次，摸存活数张牌并分配；未获得者可以视为使用杀。
    'myriad.yangxiu.danlao': {
        'active': True,
        'limit': 1,
        'limit_scope': 'PHASE',
        'effects': [{'op': 'DANLAO'}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'DANLAO_QUEUE', 'args': [OWNER]},
             'effects': [{'op': 'DANLAO_CONTINUE'}]},
        ],
    },
    # 杨修 鸡肋：受到伤害后声明一种类别，伤害来源直到其下回合开始不能使用/打出。
    'myriad.yangxiu.jilei': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': {'op': 'JILEI_READY', 'args': [OWNER]},
             'effects': [{'op': 'JILEI'}]},
        ],
    },
    # 沙摩柯 蒺藜：一回合内使用或打出的第X张牌（X为攻击范围）时可摸X张。
    'myriad.shamoke.jili': {
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': True,
             'when': {'op': 'JILI_READY', 'args': [OWNER]},
             'effects': [{'op': 'JILI'}]},
        ],
    },
    # 沙摩柯 引弓：出牌阶段限一次收回武器；本回合使用更大攻击范围武器后可当杀使用。
    'myriad.shamoke.yingong': {
        'active': True,
        'limit': 1,
        'limit_scope': 'PHASE',
        'condition': {'op': 'YINGONG_READY', 'args': [OWNER]},
        'effects': [{'op': 'YINGONG'}],
        'listeners': [
            {'stage': 'AFTER_EQUIP', 'optional': True,
             'when': {'op': 'YINGONG_TRIGGER', 'args': [OWNER]},
             'effects': [{'op': 'YINGONG_USE'}]},
        ],
    },
    # 糜竺 资援：出牌阶段限一次，将点数和为13的手牌交给一名其他角色，其回复1点体力。
    'myriad.mizhu.ziyuan': {
        'active': True,
        'limit': 1,
        'limit_scope': 'PHASE',
        'kan_ziyuan': True,
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 'AVAILABLE'},
        'target': {'other': True},
        'effects': [{'op': 'ZIYUAN'}],
    },
    # 糜竺 巨贾：锁定技，手牌上限+X；游戏开始时多摸X张（X为体力上限）。
    'myriad.mizhu.jvgu': {
        'queries': [
            {'property': 'hand_limit', 'operation': 'ADD',
             'value': {'op': 'MAX_HP', 'args': [OWNER]}},
        ],
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'when': {'op': 'JVGU_START', 'args': [OWNER]},
             'effects': [{'op': 'JVGU'}]},
        ],
    },
    # 郭女王 易宠：准备阶段指定其他角色与花色，获得其该花色装备与一张手牌，
    # 令其获得“雀”直到你下个回合开始；其获得该花色牌时你获得之。
    'myriad.guonvwang.yichong': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': True,
             'when': eq(SOURCE, OWNER),
             'effects': [{'op': 'YICHONG'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'YICHONG_CATCH_READY', 'args': [OWNER]},
             'effects': [{'op': 'YICHONG_CATCH'}]},
            {'stage': 'TURN_START', 'optional': False,
             'when': eq(SOURCE, OWNER),
             'effects': [{'op': 'YICHONG_CLEAR'}]},
        ],
    },
    # 郭女王 诬诽：杀的伤害视为雀标记角色造成；自己受伤后可令体力大于1的雀角色受伤。
    'myriad.guonvwang.wufei': {
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'WUFEI_SOURCE_READY', 'args': [OWNER]},
             'effects': [{'op': 'WUFEI_SOURCE'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': {'op': 'WUFEI_HURT_READY', 'args': [OWNER]},
             'effects': [{'op': 'WUFEI_PUNISH'}]},
        ],
    },
    # 阮慧 明察：摸牌阶段开始时亮出牌堆顶两张，可获得其中点数不大于8的牌并放弃摸牌。
    'myriad.ruanhui.mingcha': {
        'stage': 'PHASE_START_DRAW',
        'optional': True,
        'when': eq(SOURCE, OWNER),
        'effects': [{'op': 'MINGCHA'}],
    },
    # 阮慧 敬重：弃牌阶段弃置过黑色牌，可指定角色，其下回合出牌阶段使用牌进弃牌堆后你获得之。
    'myriad.ruanhui.jingzhong': {
        'listeners': [
            {'stage': 'PHASE_END_DISCARD', 'optional': True,
             'when': {'op': 'JINGZHONG_READY', 'args': [OWNER]},
             'effects': [{'op': 'JINGZHONG'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'JINGZHONG_CATCH_READY', 'args': [OWNER]},
             'effects': [{'op': 'JINGZHONG_CATCH'}]},
            {'stage': 'TURN_END', 'optional': False,
             'when': {'op': 'JINGZHONG_CLEAR_READY', 'args': [OWNER]},
             'effects': [{'op': 'JINGZHONG_CLEAR'}]},
        ],
    },
}
