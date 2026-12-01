"""极/志系列武将技能程序。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

NAME = ref('event.payload.card_view.name')
CATEGORY = ref('event.payload.card_view.category')
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 志朱士行 寻经：出牌阶段限一次，观看牌堆顶一张并沿上家链索牌，
    # 若获得同花色牌则交X张手牌给一名其他角色。
    'zhi.zhushixing.xunjing': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'XUNJING'}],
    },
    # 志朱士行 求索：首个回合开始获得点数为2的非装备牌，失去时追踪+1点数。
    'zhi.zhushixing.qiusuo': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', {'ref': 'world.turn_state.actor'}, OWNER),
             'effects': [{'op': 'QIUSUO'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'QIUSUO_WATCH'}]},
        ],
    },

    # 志孙权 承帆：锁定技，摸牌阶段改为获得等量张点数10~J的牌（+1张）。
    'zhi.sunquan.chengfan': {
        'listeners': [
            {'stage': 'DRAW_MODIFY', 'optional': False,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('EQ', {'ref': 'event.payload.reason'},
                               'phase_draw')),
             'effects': [{'op': 'CHENGFAN'}]},
        ],
        'queries': [{'property': 'slash_limit', 'operation': 'SET',
                     'value': None}],
    },
    # 志孙权 镇舷：出牌阶段限三次重铸一张牌（同点数不可重复）。
    'zhi.sunquan.zhenxian': {
        'active': True, 'limit': 3, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'effects': [{'op': 'ZHENXIAN'}],
    },
    # 志孙权 犁海（成器2）：出牌阶段结束时若装备为全场最多，承帆强化；
    # 下个弃牌阶段改为摸牌阶段。
    'zhi.sunquan.lihai': {
        'listeners': [
            {'stage': 'PHASE_END_PLAY', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'LIHAI'}, {'op': 'LIHAI_MARK'}]},
            {'stage': 'PHASE_START_DISCARD', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'LIHAI_SKIP'}]},
        ],
    },
    # 志徐氏 勠仇：受到伤害后，本轮每项限一次：连环/各摸牌/下张杀加成。
    'zhi.xushi.liaochou': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'LIAOCHOU'}]},
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'persistent_rule': True,
             'when': expr('LIAOCHOU_BONUS'),
             'effects': [{'op': 'LIAOCHOU_APPLY'}]},
        ],
    },
    # 志徐氏 誓诛（成器2）：准备阶段若已受伤回复1点并选择未执行过的一项。
    'zhi.xushi.shizhu': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': True,
             'persistent_rule': True,
             'when': expr('SHIZHU_READY'),
             'effects': [{'op': 'SHIZHU'}]},
        ],
    },

    # 志伏皇后 危鸾：每轮开始分配+1值到双方；总加值不等则各失去1点体力。
    'zhi.fuhuanghou.weiluan': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': True,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WEILUAN'}]},
            {'stage': 'DRAW_MODIFY', 'optional': False,
             'persistent_rule': True,
             'when': expr('WEILUAN_DRAW'),
             'effects': [{'op': 'EVENT_ADD', 'field': 'count', 'value': 1}]},
        ],
    },
    # 志伏皇后 纾隤：限定技，令一名角色不能成为其他角色普通锦囊的目标。
    'zhi.fuhuanghou.shuhui': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'effects': [{'op': 'SHUHUI'}],
    },
    # 志伏皇后 祛僭：出牌阶段限一次，视为使用一张【杀】。
    'zhi.fuhuanghou.qujian': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'QUJIAN'}],
    },
    # 志张角 众信：使用非装备牌结算后，令一名其他角色获得此牌并选择一项。
    'zhi.zhangjiao.zhongxin': {
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': True,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('NE', CATEGORY, '装备牌')),
             'effects': [{'op': 'ZHONGXIN'}]},
        ],
    },
    # 志张角 天启：出牌阶段限一次，将目标手牌中本回合被使用过牌名的牌
    # 置于其武将牌上，直到其下次受到伤害。
    'zhi.zhangjiao.tianqi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'TIANQI'}],
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'TIANQI_RETURN'}]},
        ],
    },

    # 志曹操 贰材（移志技）：昔——令体力小于你的角色回复值时+1；
    # 今——对手牌少于你的角色造成伤害时+1。使用牌结算后若已失去所有手牌，
    # 可令济时增加基本牌名、摸两张并移志。
    'zhi.caocao.ercai': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'ZHI_INIT'}]},
            {'stage': 'RECOVER_MODIFY', 'optional': False,
             'persistent_rule': True,
             'when': expr('ERCAI_XI'),
             'effects': [{'op': 'EVENT_ADD', 'field': 'amount', 'value': 1}]},
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'persistent_rule': True,
             'when': expr('ERCAI_JIN'),
             'effects': [{'op': 'EVENT_ADD', 'field': 'amount', 'value': 1}]},
            {'stage': 'CARD_USE_END', 'optional': True,
             'persistent_rule': True,
             'when': expr('YIZHI_READY'),
             'effects': [{'op': 'YIZHI'}]},
        ],
    },
    # 志曹操 权时：每回合限一次，受到伤害后可获得X张点数6~9的牌，交给
    # 伤害来源其中任意张，然后获得造成此伤害的牌。
    'zhi.caocao.quanshi': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'limit': 1, 'limit_scope': 'TURN',
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'QUANSHI'}]},
        ],
    },
    # 志曹操 济时：每轮每种牌名限一次，弃一张牌视为使用【桃】。
    'zhi.caocao.jishi': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'effects': [{'op': 'JISHI'}],
    },
    # 志曹节 违器（移志技）：游戏开始时选择一名其他角色；其出牌阶段开始时
    # 观看其手牌并选择至多X张；这些牌结算后昔交你一张手牌、今你摸一张。
    'zhi.caojie.weiqi': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WEIQI_CHOOSE'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'persistent_rule': True,
             'when': expr('WEIQI_READY'),
             'effects': [{'op': 'WEIQI_MARK'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WEIQI_WATCH_USED'}]},
        ],
    },
    # 志曹节 向义：违器角色造成伤害后你摸两张；你于回合外造成伤害后令其
    # 手牌摸至你的手牌数（至多5）。
    'zhi.caojie.xiangyi': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'XIANGYI_BOUND'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'XIANGYI_SELF'}]},
        ],
    },

    # 荀彧 举贤：你的回合内，其他角色的牌因使用/打出/弃置进入弃牌堆时获得之
    # （每回合至多3张）。
    'ji.xunyu.juxian': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': expr('JUXIAN_READY'),
             'effects': [{'op': 'JUXIAN'}]},
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', {'ref': 'world.turn_state.actor'}, OWNER),
             'effects': [{'op': 'XUNYU_RESET'}]},
        ],
    },
    # 荀彧 先识：每轮限一次，一名其他角色摸牌阶段开始时，观看牌堆顶三张并
    # 用任意张手牌替换等量。
    'ji.xunyu.xianshi': {
        'listeners': [
            {'stage': 'PHASE_START_DRAW', 'optional': True,
             'limit': 1, 'limit_scope': 'ROUND',
             'when': expr('NE', SOURCE, OWNER),
             'effects': [{'op': 'XIANSHI'}]},
        ],
    },
    # 荀彧 王佐：每回合限一次，跳过摸牌/出牌/弃牌阶段之一，令一名其他角色
    # 获得一个相同的阶段。
    'ji.xunyu.wangzuo': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': True,
             'limit': 1, 'limit_scope': 'TURN',
             'when': expr('EQ', {'ref': 'world.turn_state.actor'}, OWNER),
             'effects': [{'op': 'WANGZUO'}]},
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WANGZUO_GRANT'}]},
            {'stage': 'PHASE_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'WANGZUO_RESET'}]},
        ],
    },

    # 孔融 讥谏：出牌阶段结束时秘密标记一张基本牌/锦囊牌；此牌于你的回合外
    # 进入弃牌堆时，你可以对一名其他角色造成1点伤害。
    'ji.kongrong.jijian': {
        'listeners': [
            {'stage': 'PHASE_END_PLAY', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'JIJIAN_MARK'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'persistent_rule': True,
             'when': expr('JIJIAN_READY'),
             'effects': [{'op': 'JIJIAN_HIT'}]},
        ],
    },
    # 孔融 诤仁：有角色受到过伤害的回合结束时，可以令当前回合角色执行一项
    # 本轮未被执行过的选项（交牌/弃牌令摸/花色交换）。
    'ji.kongrong.zhengren': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'ZHENGREN_MARK'}]},
            {'stage': 'TURN_END', 'optional': True,
             'persistent_rule': True,
             'when': expr('ZHENGREN_READY'),
             'effects': [{'op': 'ZHENGREN'}]},
        ],
    },

    # 姜维 鼓进：锁定技，每名角色回合结束时，若本回合你未被其他角色使用牌
    # 指定为目标，获得2点谋略值；抵消他人对你使用的【杀】后获得2点。
    'ji.jiangwei.gujin': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('NE', SOURCE, OWNER)),
             'effects': [{'op': 'GUJIN_MARK_TARGET'}]},
            {'stage': 'TURN_END', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'GUJIN_TURN_END'}]},
            {'stage': 'SLASH_DODGED', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', TARGET, OWNER),
             'effects': [{'op': 'GUJIN_DODGE'}]},
        ],
    },
    # 姜维 屈谋：出牌阶段开始时，可令本回合前三张基本牌/普通锦囊无距离、
    # 无次数限制且可多选一个目标；三张用完后本回合不能再使用此类牌。
    'ji.jiangwei.qumou': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'QUMOU'}],
        'listeners': [
            {'stage': 'CARD_USE_DECLARE', 'optional': False,
             'when': expr('QUMOU_ACTIVE'),
             'effects': [{'op': 'QUMOU_APPLY'}]},
            {'stage': 'CARD_USE_DECLARE', 'optional': False,
             'persistent_rule': True,
             'when': expr('QUMOU_LOCKED'),
             'effects': [{'op': 'QUMOU_PROHIBIT'}]},
        ],
    },

    # 司马懿 隐忍：回合开始时，可跳过出牌和弃牌阶段；若如此做，依次获得
    # 奸雄/行殇/明鉴的效果（本模型内联实现，作为简化项记录）。
    'ji.simayi.yinren': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': True,
             'when': expr('EQ', {'ref': 'world.turn_state.actor'}, OWNER),
             'effects': [{'op': 'YINREN'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('GE', {'op': 'YINREN_LEVEL'}, 1)),
             'effects': [{'op': 'YINREN_JIANXIONG'}]},
            {'stage': 'DEATH_EFFECT', 'optional': True,
             'persistent_rule': True,
             'when': expr('GE', {'op': 'YINREN_LEVEL'}, 2),
             'effects': [{'op': 'YINREN_XINGSHANG'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('GE', {'op': 'YINREN_LEVEL'}, 3)),
             'effects': [{'op': 'YINREN_MINGJIAN'}]},
        ],
    },
    # 司马懿 夺权：结束阶段，观看一名角色手牌并指定一种类型；其使用的下一张
    # 同类型牌无效，此牌进入弃牌堆后你可以使用/获得之。
    'ji.simayi.duoquan': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'DUOQUAN'}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'persistent_rule': True,
             'when': expr('DUOQUAN_MATCH'),
             'effects': [{'op': 'DUOQUAN_NULLIFY'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', 1, 1),
             'effects': [{'op': 'DUOQUAN_GAIN'}]},
        ],
    },

    # 黄月英 妙笔：出牌阶段锦囊牌结算结束后，可将此牌置于一个目标的武将牌上
    # （同名牌每回合限一次）；拥有妙笔牌的角色的准备阶段须选择：交给你一张
    # 锦囊牌并移去，或由你对其使用妙笔牌。
    'ji.huangyueying.miaobi': {
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': True,
             'persistent_rule': True,
             'when': expr('AND', expr('EQ', SOURCE, OWNER),
                          expr('EQ', CATEGORY, '锦囊牌')),
             'effects': [{'op': 'MIAOBI_PLACE'}]},
            {'stage': 'PHASE_START_PREPARE', 'optional': False,
             'persistent_rule': True,
             'when': expr('MIAOBI_PREPARE'),
             'effects': [{'op': 'MIAOBI_RESOLVE'}]},
        ],
    },
    # 黄月英 慧心：回合开始时，装备区牌数偶数拥有【集智】，奇数拥有【祭风】。
    'ji.huangyueying.huixin': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': expr('EQ', {'ref': 'world.turn_state.actor'}, OWNER),
             'effects': [{'op': 'HUIXIN_SYNC'}]},
        ],
    },
    # 黄月英 祭风：出牌阶段限一次，弃一张手牌，随机获得牌堆一张锦囊牌。
    'ji.huangyueying.jifeng': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1},
        'effects': [{'op': 'JIFENG'}],
    },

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
