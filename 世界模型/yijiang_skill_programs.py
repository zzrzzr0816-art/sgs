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
    # 简雍 巧说：出牌阶段限一次，与一名角色拼点；赢则本阶段使用下一张基本牌
    # 或普通锦囊可以多/少选目标且无距离，没赢则本阶段不能使用锦囊牌。
    'annual.jianyong.qiaoshuo': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True, 'requires_hand': True},
        'effects': [{'op': 'QIAOSHUO'}],
        'listeners': [
            {'stage': 'CARD_USE_DECLARE', 'optional': False,
             'persistent_rule': True,
             'when': expr('QIAOSHUO_LOST'),
             'effects': [{'op': 'QIAOSHUO_PROHIBIT'}]},
        ],
    },
    # 简雍 纵适：当你拼点后，赢则随机获得一张锦囊牌，没赢则获得你拼点的牌。
    'annual.jianyong.zongshi': {
        'listeners': [
            {'stage': 'PINDIAN_END', 'optional': True,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'ZONGSHI'}]},
        ],
    },
    # 沮授 渐营：出牌阶段使用牌时，若与此阶段上一张牌花色或点数相同，
    # 可以摸一张牌；出牌阶段限一次，可指定一种花色，令本阶段下一张基本牌或
    # 普通锦囊牌视为此花色。
    'annual.jushou.jianying': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'JIANYING_SUIT'}],
        'listeners': [
            {'stage': 'CARD_USING', 'optional': True,
             'when': expr('JIANYING_MATCH'),
             'effects': [{'op': 'DRAW', 'player': OWNER, 'count': 1}]},
            {'stage': 'CARD_USING', 'optional': False,
             'when': expr('JIANYING_PENDING'),
             'effects': [{'op': 'JIANYING_APPLY'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'JIANYING_TRACK'}]},
        ],
    },
    # 沮授 矢北：锁定技，受伤后按本回合受伤次数执行：回复1/随机弃双方各一张/
    # 失去所有体力。
    'annual.jushou.shibei': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'SHIBEI'}]},
        ],
    },
    # 刘谌 战绝：可将所有手牌当【决斗】使用；结算后你与受伤角色各摸一张，
    # 若同一阶段以此法摸过两张以上则失效至阶段结束。
    'annual.liuchen.zhanjue': {
        'active': True, 'requires_hand': True,
        'condition': expr('ZHANJUE_READY'),
        'effects': [{'op': 'ZHANJUE'}],
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'ZHANJUE_MARK_DAMAGED'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'ZHANJUE_AFTER'}]},
        ],
    },
    # 刘谌 勤王：需要打出【杀】时，可以令另一名角色替你打出一张【杀】。
    'annual.liuchen.qinwang': {
        'listeners': [
            {'stage': 'RESPONSE_WINDOW_OPEN', 'optional': True,
             'persistent_rule': True,
             'when': expr('QINWANG_WINDOW'),
             'effects': [{'op': 'QINWANG'}]},
        ],
    },
    # 孙鲁班 谮毁：出牌阶段限一次，当你使用【杀】或普通锦囊牌指定唯一目标时，
    # 可令另一名角色选择：交给你一张牌并代替你成为使用者，或令其也成为目标。
    'annual.sunluban.zenghui': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'limit': 1, 'limit_scope': 'PHASE',
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('OR', expr('IN', NAME, SLASH),
                               expr('EQ', {'ref': 'event.payload.card_view.category'},
                                    '锦囊牌'))),
             'effects': [{'op': 'ZENGHUI'}]},
        ],
    },
    # 孙鲁班 骄矜：受到其他角色造成的伤害时，可以弃置一张装备牌，此伤害-1。
    'annual.sunluban.jiaojin': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('NE', SOURCE, OWNER),
                          expr('GT', expr('EQUIPMENT_COUNT', OWNER), 0)),
             'choice_cards': {'zones': ['EQUIPMENT'], 'min': 1, 'max': 1},
             'effects': [{'op': 'DISCARD_SELECTED'},
                         {'op': 'EVENT_ADD', 'field': 'amount', 'value': -1}]},
        ],
    },
    # 郭图逢纪 急攻：出牌阶段开始时，可以摸两张牌；若如此做，本回合你的
    # 手牌上限为本回合造成的伤害数。
    'annual.guotufengji.jigong': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'JIGONG'}],
        'queries': [{'property': 'hand_limit', 'operation': 'SET',
                     'value': {'op': 'TURN_DAMAGE_DEALT',
                               'args': [{'ref': 'owner'}]},
                     'when': expr('JIGONG_ACTIVE')}],
    },
    # 郭图逢纪 饰非：需要闪时，令当前回合角色摸一张；若其手牌不为全场唯一
    # 最多，弃置手牌最多角色的一张牌，视为使用或打出一张【闪】。
    'annual.guotufengji.shifei': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('IN', NAME, SLASH)),
             'effects': [{'op': 'SHIFEI'}]},
        ],
    },
    # 刘封 陷嗣：准备阶段将至多两名角色各一张牌置于武将牌上称“逆”；
    # 有角色需要对你使用【杀】时，可移去两张逆（近似：令该杀对你无效）。
    'annual.liufeng.xiansi': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'XIANSI'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'persistent_rule': True,
             'when': expr('XIANSI_READY'),
             'effects': [{'op': 'XIANSI_YI'}]},
        ],
    },
    # 钟繇 佐定：其他角色出牌阶段使用黑桃牌指定目标后，若此阶段此前无伤害，
    # 可以令其中一个目标摸一张牌。
    'annual.zhongyao.zuoding': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'persistent_rule': True,
             'when': expr('ZUODING_READY'),
             'effects': [{'op': 'ZUODING'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'ZUODING_MARK'}]},
        ],
    },
    # 钟繇 活墨：将一张黑色非基本牌置于牌堆顶，视为使用一张本回合未用过的
    # 基本牌（仅出牌阶段主动发动，响应窗口转化记为简化项）。
    'annual.zhongyao.huomo': {
        'active': True,
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1},
        'effects': [{'op': 'HUOMO'}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'HUOMO_TRACK'}]},
        ],
    },
    # 刘表 自守：摸牌阶段，可以多摸三张牌；若如此做，本回合使用牌不能选择
    # 其他角色为目标。
    'annual.liubiao.zishou': {
        'listeners': [
            {'stage': 'DRAW_MODIFY', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('EQ', {'ref': 'event.payload.reason'},
                               'phase_draw')),
             'effects': [{'op': 'ZISHOU_ACTIVATE'},
                         {'op': 'EVENT_ADD', 'field': 'count', 'value': 3}]},
        ],
        'queries': [{'property': 'use_against_prohibited',
                     'value': {'op': 'ZISHOU_TARGETS'}}],
    },
    # 刘表 宗室：锁定技，手牌上限+X（X为场上其他存活角色数）；准备阶段若
    # 手牌数大于体力值，本回合出杀次数+X。
    'annual.liubiao.zongshi': {
        'queries': [{'property': 'hand_limit', 'operation': 'ADD',
                     'value': {'op': 'ZONGSHI_HAND_BONUS'}},
                    {'property': 'slash_limit', 'operation': 'ADD',
                     'value': {'op': 'ZONGSHI_SLASH_BONUS'}}],
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': False,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('GT', expr('HAND_COUNT', OWNER),
                               expr('HP', OWNER))),
             'effects': [{'op': 'ZONGSHI_MARK'}]},
        ],
    },
    # 公孙渊 怀异：出牌阶段限一次，展示所有手牌并弃置一种颜色的牌，
    # 然后获得至多X名其他角色各一张牌（X为弃置的手牌数）。
    'annual.gongsunyuan.huaiyi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'HUAIYI'}],
    },
    # 张松 强识：出牌阶段开始时，可以展示一名其他角色的一张手牌；
    # 本回合使用与其类别相同的牌时可以摸一张牌。
    'annual.zhangsong.qiangshi': {
        'listeners': [
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'QIANGSHI_REVEAL'}]},
            {'stage': 'CARD_USING', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'QIANGSHI_DRAW'}]},
        ],
    },
    # 张松 献图：其他角色出牌阶段开始时，可以摸两张并交给其两张；
    # 此阶段结束时若其未杀死过角色，你失去1点体力。
    'annual.zhangsong.xiantu': {
        'listeners': [
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': expr('NE', SOURCE, OWNER),
             'effects': [{'op': 'XIANTU'}]},
            {'stage': 'DEATH_EFFECT', 'optional': False, 'persistent_rule': True,
             'when': expr('LIVING', OWNER),
             'effects': [{'op': 'XIANTU_MARK_KILL'}]},
            {'stage': 'PHASE_END_PLAY', 'optional': False, 'persistent_rule': True,
             'when': expr('NE', SOURCE, OWNER),
             'effects': [{'op': 'XIANTU_END'}]},
        ],
    },
    # 曹休 千驹：锁定技，若你已受伤，你计算与其他角色距离-X（X为已损失体力）。
    'annual.caoxiu.qianju': {
        'queries': [{'property': 'distance', 'operation': 'ADD',
                     'value': {'op': 'MUL', 'args': [
                         -1, {'op': 'LOST_HP', 'args': [OWNER]}]}}],
    },
    # 曹休 倾袭：当你对其他角色造成伤害时，令其选择弃牌并卸武器，或令伤害+1。
    'annual.caoxiu.qingxi': {
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': True,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('NE', TARGET, OWNER)),
             'effects': [{'op': 'QINGXI'}]},
        ],
    },
    # 曹叡 恢拓：受到伤害后，令一名角色判定；红色回复1，黑色摸X张（X=伤害数）。
    'annual.caorui.huituo': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'HUITUO'}]},
        ],
    },
    # 曹叡 明鉴：出牌阶段限一次，将所有手牌交给一名其他角色；
    # 其下回合手牌上限+1、出杀次数上限+1。
    'annual.caorui.mingjian': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'MINGJIAN'}],
    },
    # 曹冲 称象：受到伤害后，可以亮出牌堆顶四张，获得点数之和<=13的任意张。
    'annual.caochong.chengxiang': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'CHENGXIANG'}]},
        ],
    },
    # 曹冲 仁心：每轮限一次，其他角色受到致命伤害时，可以弃一张牌转移给自己。
    'annual.caochong.renxin': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': True,
             'limit': 1, 'limit_scope': 'ROUND',
             'when': expr('AND', expr('NE', TARGET, OWNER),
                          expr('GT', {'ref': 'event.payload.amount'}, 0),
                          expr('LE', expr('HP', TARGET),
                               {'ref': 'event.payload.amount'}),
                          expr('GT', expr('OWN_CARD_COUNT', OWNER), 0)),
             'choice_cards': {'zones': ['HAND'], 'min': 1, 'max': 1},
             'effects': [{'op': 'DISCARD_SELECTED'},
                         {'op': 'RENXIN_TRANSFER'}]},
        ],
    },
    # 虞翻 纵玄：你的牌因弃置进入弃牌堆后，可以将其中任意张置于牌堆顶。
    'annual.yufan.zongxuan': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': expr('EQ', {'ref': 'event.payload.reason'}, 'discard'),
             'effects': [{'op': 'ZONGXUAN'}]},
        ],
    },
    # 虞翻 直言：结束阶段，令一名角色摸一张并展示；装备牌则其使用并回复1，
    # 否则你摸一张。
    'annual.yufan.zhiyan': {
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'ZHIYAN'}]},
        ],
    },
    # 荀攸 奇策：出牌阶段限一次，你可以将所有手牌当任意一张普通锦囊牌使用。
    'annual.xunyou.qice': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'requires_hand': True,
        'effects': [{'op': 'QICE'}],
    },
    # 荀攸 智愚：当你受到伤害后，可以摸一张牌并展示所有手牌；
    # 若颜色均相同，伤害来源弃置一张手牌。
    'annual.xunyou.zhiyu': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'ZHIYU'}]},
        ],
    },
    # 顾雍 慎行：出牌阶段，你可以弃置X张牌然后摸一张牌（X为本阶段发动次数）。
    'annual.guyong.shenxing': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 'AVAILABLE'},
        'effects': [{'op': 'SHENXING'}],
    },
    # 顾雍 秉壹：结束阶段，可以展示所有手牌；若颜色均相同，
    # 令至多X名角色各摸一张牌（X为你的手牌数）。
    'annual.guyong.bingyi': {
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'BINGYI'}]},
        ],
    },
    # 韩当 弓骑（一将基础版）：出牌阶段限一次，弃置一张牌，本阶段攻击范围无限；
    # 若弃置装备牌，可以弃置一名其他角色的一张牌。
    'annual.handang.gongqi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'effects': [{'op': 'GONGQI_BASE'}],
    },
    # 韩当 解烦（一将基础版）：限定技，选择一名角色；所有角色各选择
    # 弃置一张武器牌，或令该角色摸一张牌。
    'annual.handang.jiefan': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'target': {'living': True},
        'effects': [{'op': 'JIEFAN_BASE'}],
    },
    # 蔡夫人 窃听（一将基础版）：其他角色回合结束时，若其本回合未对另一名角色
    # 造成过伤害，可以三选一：获得其一张手牌/获得其装备区一张牌/摸一张牌。
    'annual.caifuren.qieting': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False, 'persistent_rule': True,
             'when': expr('NE', SOURCE, TARGET),
             'effects': [{'op': 'QIETING_BASE_MARK'}]},
            {'stage': 'TURN_END', 'optional': True, 'persistent_rule': True,
             'when': expr('AND', expr('NE', SOURCE, OWNER),
                          expr('NE', SOURCE, None)),
             'effects': [{'op': 'QIETING_BASE'}]},
        ],
    },
    # 蔡夫人 献州（一将基础版）：限定技，交给其他角色装备区所有牌，
    # 然后其选择令你回复X体力或分配X点伤害。
    'annual.caifuren.xianzhou': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'target': {'other': True},
        'effects': [{'op': 'XIANZHOU_BASE'}],
    },
    # 钟会 权计（一将基础版）：每当你受到1点伤害后，可以摸一张牌并将一张手牌
    # 置于武将牌上称为“权”；你的手牌上限+X（X为权的数量）。
    'annual.zhonghui.quanji': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('GT', {'ref': 'event.payload.final_amount'}, 0)),
             'effects': [{'op': 'QUANJI'}]},
        ],
        'queries': [{'property': 'hand_limit', 'operation': 'ADD',
                     'value': {'op': 'QUAN_COUNT'}}],
    },
    # 钟会 自立：觉醒技，准备阶段若权>=3，减1点体力上限，回复1或摸2，然后获得排异。
    'annual.zhonghui.zili': {
        'stage': 'PHASE_START_PREPARE', 'optional': False,
        'when': expr('AND', expr('EQ', SOURCE, OWNER),
                     expr('GE', {'op': 'QUAN_COUNT'}, 3)),
        'effects': [{'op': 'ZILI', 'skill': 'annual.钟会.skill_3'}],
    },
    # 朱桓 平寇（一将基础版）：回合结束后，对至多X名其他角色各造成1点伤害
    # （X为本回合跳过的阶段数）；与界版相比不获得装备牌。
    'annual.zhuhuan.pingkou': {
        'listeners': [
            {'stage': 'TURN_END', 'optional': True,
             'when': expr('EQ', OWNER, {'ref': 'world.turn_state.actor'}),
             'effects': [{'op': 'PINGKOU_ARM'}]},
            {'stage': 'TURN_START', 'optional': False, 'persistent_rule': True,
             'when': expr('LIVING', OWNER),
             'effects': [{'op': 'PINGKOU_BASE'}]},
        ],
    },
    # 夏侯氏 樵拾：任意角色的结束阶段，若你的手牌数不为全场最多，则你摸1张牌。
    'annual.xiahoushi.qiaoshi': {
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'when': expr('NOT_MAX_HAND'),
             'effects': [{'op': 'DRAW', 'player': OWNER, 'count': 1}]},
        ],
    },
    # 夏侯氏 燕语：出牌阶段，你可以重铸【杀】；出牌阶段结束时，你可以令一名
    # 男性角色摸X张牌（X为重铸【杀】的次数且至多为2）。
    'annual.xiahoushi.yanyu': {
        'active': True,
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1,
                  'names': ['杀', '火杀', '雷杀']},
        'effects': [{'op': 'YANYU_REFORGE'}],
        'listeners': [
            {'stage': 'PHASE_END_PLAY', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'YANYU_REWARD'}]},
        ],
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
