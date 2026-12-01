"""限定/谋 package programs.

A program body is the single structured rule source for one reviewed skill.
Only generic primitives are used: per-target marks are the public counter
resource, and the consume-then-optional-virtual primitive belongs to
``limited_mou_mechanisms``. Character names never dispatch behaviour.
"""

OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}
NAME = {'ref': 'event.payload.card_view.name'}
CATEGORY = {'ref': 'event.payload.card_view.category'}
SLASH = ['杀', '火杀', '雷杀']
DELAYED_TRICKS = ['乐不思蜀', '兵粮寸断', '闪电']

SKILL_LVEYING = 'limited.谋刘赪.skill_1'
SKILL_YINGWU = 'limited.谋刘赪.skill_2'
MARK = '椎'

PROGRAMS = {
    # 谋刘赪 掠影：使用【杀】指定一名角色为目标后获得一个“椎”标记；
    # 【杀】结算结束后若“椎”不少于两个，移除两个、摸一张牌，
    # 并可以选择一名角色视为对其使用一张【过河拆桥】。
    'limited.liucheng.lveying': {'listeners': [
        {'stage': 'TARGET_CONFIRMED', 'optional': False,
         'when': {'op': 'AND', 'args': [
             {'op': 'EQ', 'args': [SOURCE, OWNER]},
             {'op': 'IN', 'args': [NAME, SLASH]}]},
         'effects': [{'op': 'RESOURCE_ADD', 'player': OWNER,
                      'resource': MARK, 'value': 1}]},
        {'stage': 'CARD_USE_END', 'optional': False,
         'when': {'op': 'AND', 'args': [
             {'op': 'EQ', 'args': [SOURCE, OWNER]},
             {'op': 'IN', 'args': [NAME, SLASH]},
             {'op': 'GE', 'args': [
                 {'op': 'RESOURCE', 'args': [OWNER, MARK]}, 2]}]},
         'effects': [{'op': 'CONSUME_MARK_OPTIONAL_VIRTUAL', 'mark': MARK,
                      'cost': 2, 'draw': 1, 'name': '过河拆桥',
                      'ignore_limit': False}]}]},

    # 谋刘赪 莺舞：使用普通锦囊牌指定一名角色为目标后，若拥有“掠影”，
    # 获得一个“椎”标记；普通锦囊牌结算结束后若“椎”不少于两个，
    # 移除两个、摸一张牌，并可以选择一名角色视为对其使用一张无次数限制的【杀】。
    'limited.liucheng.yingwu': {'listeners': [
        {'stage': 'TARGET_CONFIRMED', 'optional': False,
         'when': {'op': 'AND', 'args': [
             {'op': 'EQ', 'args': [SOURCE, OWNER]},
             {'op': 'EQ', 'args': [CATEGORY, '锦囊牌']},
             {'op': 'NOT_IN', 'args': [NAME, DELAYED_TRICKS]},
             {'op': 'HAS_SKILL', 'args': [SKILL_LVEYING]}]},
         'effects': [{'op': 'RESOURCE_ADD', 'player': OWNER,
                      'resource': MARK, 'value': 1}]},
        {'stage': 'CARD_USE_END', 'optional': False,
         'when': {'op': 'AND', 'args': [
             {'op': 'EQ', 'args': [SOURCE, OWNER]},
             {'op': 'EQ', 'args': [CATEGORY, '锦囊牌']},
             {'op': 'NOT_IN', 'args': [NAME, DELAYED_TRICKS]},
             {'op': 'GE', 'args': [
                 {'op': 'RESOURCE', 'args': [OWNER, MARK]}, 2]}]},
         'effects': [{'op': 'CONSUME_MARK_OPTIONAL_VIRTUAL', 'mark': MARK,
                      'cost': 2, 'draw': 1, 'name': '杀',
                      'ignore_limit': True}]}]},

    # 限定/SP/SP貂蝉 离魂：出牌阶段限一次，弃置一张牌并翻面；
    # 若如此做，指定一名男性角色，获得其所有手牌；出牌阶段结束时，
    # 为该角色每一点体力分配给其一张牌。
    'limited.spdiaochan.lihun': {'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'target': {'male': True, 'other': True},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'TURN_OVER', 'player': OWNER},
            {'op': 'GAIN_ALL_HAND', 'target': {'ref': 'args.target'}},
            {'op': 'DEFER_CARD_GIVEBACK', 'target': {'ref': 'args.target'},
             'count': {'op': 'HP', 'args': [{'ref': 'args.target'}]},
             'stage': 'PHASE_END_PLAY'}],
        'listeners': [{'stage': 'PHASE_END_PLAY', 'optional': False,
            'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
            'effects': [{'op': 'SETTLE_CARD_GIVEBACK'}]}]},

    # 限定/SP/SP貂蝉 闭月：结束阶段，可以摸X张牌
    # （X=本回合你造成的伤害数+1，至多为3）。
    'limited.spdiaochan.biyue': {'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'DRAW', 'player': OWNER,
            'count': {'op': 'CAP', 'args': [
                {'op': 'ADD', 'args': [
                    {'op': 'TURN_DAMAGE_DEALT', 'args': [OWNER]}, 1]}, 3]}}]},

    # 限定/谋/谋华雄 耀武：锁定技，受到【杀】伤害后摸一张牌；
    # 若此【杀】为红色，伤害来源回复1点体力或摸一张牌。
    'limited.huaxiong.yaowu': {'listeners': [
        {'stage': 'AFTER_DAMAGE', 'optional': False,
         'when': {'op': 'AND', 'args': [
             {'op': 'EQ', 'args': [TARGET, OWNER]},
             {'op': 'IN', 'args': [NAME, SLASH]}]},
         'effects': [{'op': 'YAOWU'}]}]},

    # 扬威：出牌阶段限一次，摸两张牌并获得“威”标记，此技能失效到下个回合结束阶段；
    # 拥有“威”标记时出牌阶段额外使用一张【杀】、使用【杀】无距离限制且无视防具。
    'limited.huaxiong.yangwei': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'YANGWEI'}],
        'queries': [
            {'property': 'slash_limit', 'operation': 'ADD', 'value': 1,
             'when': {'op': 'YANGWEI_ACTIVE', 'args': [OWNER]}},
            {'property': 'slash_distance_unlimited', 'value': True,
             'when': {'op': 'YANGWEI_ACTIVE', 'args': [OWNER]}},
            {'property': 'ignore_armor', 'value': True,
             'when': {'op': 'YANGWEI_ACTIVE', 'args': [OWNER]}}],
        'listeners': [
            {'stage': 'PHASE_END_PLAY', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'YANGWEI_CLEAR'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'YANGWEI_RESTORE_READY', 'args': [OWNER]},
             'effects': [{'op': 'YANGWEI_RESTORE'}]}]},

    # 限定/谋/谋吕布 无双：锁定技，杀需两张闪、决斗每次需两张杀；
    # 每回合首次使用杀或决斗造成伤害时，此伤害+1。
    'limited.lvbu.wushuang': {
        'queries': [{'property': 'slash_response_count', 'value': 2},
                    {'property': 'duel_response_count', 'value': 2}],
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'FIRST_SLASH_DUEL_DAMAGE', 'args': [OWNER]}]},
             'effects': [{'op': 'EVENT_ADD', 'field': 'amount', 'value': 1}]}]},

    # 利驭：使用【杀】对其他角色造成伤害后，可获得其区域至多伤害数张牌，
    # 然后其摸一张牌；若合计获得全部类别牌，其选择令你决斗或获得无双。
    'limited.lvbu.liyu': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'IN', 'args': [NAME, SLASH]},
            {'op': 'NE', 'args': [TARGET, OWNER]},
            {'op': 'LIVING', 'args': [TARGET]}]},
        'effects': [{'op': 'LVYU'}],
        'listeners': [
            {'stage': 'TURN_END', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'LVYU_RELEASE_TARGET', 'args': ['limited.lvbu.liyu']},
             'effects': [{'op': 'LVYU_RELEASE'}]}]},

    # 限定/谋/谋吕蒙 克己：出牌阶段各限一次，弃一张手牌得1点护甲，
    # 或失去1点体力得2点护甲；手牌上限+护甲值；非濒死时无法使用【桃】。
    'limited.lvmeng.keji': {
        'active': True,
        'condition': {'op': 'KEJI_AVAILABLE',
                      'args': [OWNER, 'limited.lvmeng.keji']},
        'effects': [{'op': 'KEJI'}],
        'queries': [
            {'property': 'hand_limit', 'operation': 'ADD',
             'value': {'op': 'ARMOR', 'args': [OWNER]}},
            {'property': 'turn_card_use_prohibited',
             'value': {'op': 'KEJI_TAO_BAN', 'args': []}}]},

    # 夺荆：使用【杀】指定其他角色为目标后，可失去1点护甲使此杀无视防具，
    # 获得其一张手牌，本阶段额外使用一次【杀】。
    'limited.lvmeng.duojing': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'IN', 'args': [NAME, SLASH]},
            {'op': 'NE', 'args': [TARGET, OWNER]},
            {'op': 'GT', 'args': [{'op': 'ARMOR', 'args': [OWNER]}, 0]}]},
        'effects': [{'op': 'DUOJING'}]},

    # 限定/谋/谋周瑜 英姿：锁定技，摸牌阶段每满足一项额外摸一张牌，
    # 本回合手牌上限+1且“反间”发动次数+1。
    'limited.zhouyu.yingzi': {
        'stage': 'DRAW_MODIFY', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [TARGET, OWNER]},
            {'op': 'EQ', 'args': [{'ref': 'event.payload.reason'}, 'phase_draw']}]},
        'effects': [{'op': 'YINGZI'}]},
    # 反间：出牌阶段限一次（英姿可增加次数），摸一张牌并展示两张含此牌的手牌，
    # 令一名其他角色获得其中一张；若其获得的不是本次摸的牌，其失去1点体力。
    'limited.zhouyu.fanjian': {
        'active': True, 'target': {'other': True}, 'requires_hand': True,
        'condition': {'op': 'FANJIAN_AVAILABLE',
                      'args': [OWNER, 'limited.zhouyu.fanjian']},
        'effects': [{'op': 'FANJIAN'}]},

    # 限定/谋/谋夏侯惇 刚烈：出牌阶段限一次，选择任意名本局对你造成过伤害的角色，
    # 各造成2点伤害（每局每名角色限一次）。
    'limited.xiahoudun.ganglie': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'condition': {'op': 'GANGLIE_AVAILABLE',
                      'args': [OWNER, 'limited.xiahoudun.ganglie']},
        'effects': [{'op': 'GANGLIE'}]},
    # 清俭：锁定技，牌非因使用进入弃牌堆时置于武将牌上（上限体力值-1，至少1）；
    # 出牌阶段结束时将这些牌分配给任意角色。
    'limited.xiahoudun.qingjian': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'QINGJIAN_READY', 'args': [OWNER]},
             'effects': [{'op': 'QINGJIAN_CATCH'}]},
            {'stage': 'PHASE_END_PLAY', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'GT', 'args': [{'op': 'SHU_COUNT', 'args': [OWNER]}, 0]}]},
             'effects': [{'op': 'QINGJIAN_DISTRIBUTE'}]}]},

    # 限定/谋/谋夏侯氏 燕语：出牌阶段限两次，弃一张【杀】摸一张牌；
    # 出牌阶段结束时令一名其他角色摸三倍弃杀数张牌。
    'limited.xiahoushi.yanyu': {
        'active': True, 'limit': 2, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1,
                  'names': ['杀', '火杀', '雷杀']},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'DRAW', 'player': OWNER, 'count': 1},
                    {'op': 'COUNTER_ADD', 'counter': 'yanyu', 'scope': 'PHASE', 'value': 1}],
        'listeners': [
            {'stage': 'PHASE_END_PLAY', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'GT', 'args': [{'op': 'YANYU_COUNT',
                                        'args': [OWNER, 'limited.xiahoushi.yanyu']}, 0]}]},
             'effects': [{'op': 'YANYU_END'}]}]},
    # 樵拾：每回合限一次，受到其他角色伤害后，来源可选择令你回复等同伤害的体力，
    # 若如此做其摸两张牌。
    'limited.xiahoushi.qiaoshi': {
        'stage': 'AFTER_DAMAGE', 'optional': False, 'limit': 1, 'limit_scope': 'TURN',
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [TARGET, OWNER]},
            {'op': 'NE', 'args': [SOURCE, OWNER]},
            {'op': 'LIVING', 'args': [SOURCE]}]},
        'effects': [{'op': 'QIAOSHI'}]},

    # 限定/谋/谋夏侯渊 神速：回合开始时选择任意项跳过阶段，并视为使用等量
    # 无距离限制的【杀】；跳过阶段重复则翻面；跳过出牌阶段对应的【杀】不可响应。
    'limited.xiahouyuan.shensu': {
        'stage': 'TURN_START', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'SHENSU'}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.payload.card_view.source_skill'},
                 'limited.xiahouyuan.shensu']},
             'effects': [{'op': 'SHENSU_CONTINUE'}]}]},
    # 整辎：回合结束时，若本回合造成的伤害不小于体力值，可回复1点体力并复原武将牌。
    'limited.xiahouyuan.zhengzi': {
        'stage': 'TURN_END', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'GE', 'args': [
                {'op': 'TURN_DAMAGE_DEALT', 'args': [OWNER]},
                {'op': 'HP', 'args': [OWNER]}]}]},
        'effects': [{'op': 'ZHENGZI'}]},

    # 限定/谋/谋孙尚香 良助：出牌阶段限一次，获得一名其他角色一张手牌
    # （本回合不计入手牌上限），然后令本阶段结姻目标选择移动装备或摸两张牌。
    'limited.sunshangxiang.liangzhu': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'LIANGZHU'}],
        'queries': [{'property': 'hand_limit_exempt_cards',
                     'value': {'op': 'LIANGZHU_EXEMPT_CARDS',
                               'args': [OWNER, 'limited.sunshangxiang.liangzhu']}}]},
    # 结姻[使命技]：出牌阶段开始时令一名男性角色选择交两张牌并回复，
    # 或令你失去良助并遭【顺手牵羊】；失败时回复1点体力、减1点体力上限并获得枭姬。
    'limited.sunshangxiang.jieyin': {
        'stage': 'PHASE_START_PLAY', 'optional': False,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'JIEYIN'}]},
    # 枭姬：失去装备区的牌后摸两张牌，然后可弃置场上的一张牌。
    'limited.sunshangxiang.xiaoji': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'GT', 'args': [
                 {'op': 'LOST_EQUIPMENT_COUNT', 'args': [OWNER]}, 0]},
             'effects': [{'op': 'XIAOJI'}]}]},

    # 限定/谋/谋孙权 制衡：出牌阶段限一次，弃任意张牌摸等量；
    # 若弃置所有手牌，额外摸“业”标记数+1张。
    'limited.sunquan.zhiheng': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 'AVAILABLE'},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'ZHIHENG'}]},
    # 统业：锁定技，结束阶段猜测装备牌数是否变化，猜对则获得“业”（至多2）。
    'limited.sunquan.tongye': {
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'TONGYE_GUESS'}]},
            {'stage': 'PHASE_START_PREPARE', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'TONGYE_CHECK'}]}]},

    # 限定/谋/谋孟获 祸首：锁定技，南蛮入侵对你无效；其他角色使用南蛮入侵
    # 造成伤害时你成为伤害来源；出牌阶段开始令一名角色本回合不能响应南蛮入侵，
    # 然后二选一。
    'limited.menghuo.huoshou': {
        'queries': [{'property': 'prohibited_names', 'value': ['南蛮入侵']}],
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.name'},
                                       '南蛮入侵']},
                 {'op': 'NE', 'args': [SOURCE, OWNER]}]},
             'effects': [{'op': 'HUOSHOU_SOURCE'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'HUOSHOU_PLAY'}]}]},
    # 再起：弃牌阶段结束时，令至多X名角色选择令你摸一张牌，
    # 或弃一张红桃牌令你回复1点体力（X为本回合造成伤害，至多3）。
    'limited.menghuo.zaiqi': {
        'stage': 'PHASE_END_DISCARD', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'GT', 'args': [
                {'op': 'TURN_DAMAGE_DEALT_TOTAL', 'args': [OWNER]}, 0]}]},
        'effects': [{'op': 'ZAIQI'}]},

    # 限定/谋/谋张辽 突袭：你的回合内限三次，非因此技能获得牌时，
    # 可将其中任意张置入弃牌堆，然后获得至多X名其他角色各一张手牌。
    'limited.zhangliao.tuxi': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True, 'limit': 3, 'limit_scope': 'TURN',
             'when': {'op': 'TUXI_READY', 'args': [OWNER, 'limited.zhangliao.tuxi']},
             'effects': [{'op': 'TUXI'}]}]},
    # 登锋：准备阶段选择一名其他角色并选择一项；背水则失去1点体力后执行其余选项。
    'limited.zhangliao.dengfeng': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'DENGFENG'}]},

    # 限定/谋/谋张飞 咆哮：锁定技，使用【杀】无次数限制；使用【杀】指定目标后，
    # 若本回合已使用过【杀】，令攻击范围内其他角色本回合非锁定技失效；
    # 若装备了武器，此【杀】伤害+1。
    'limited.zhangfei.paoxiao': {
        'queries': [{'property': 'slash_limit', 'operation': 'SET', 'value': None}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]}]},
             'effects': [{'op': 'PAOXIAO_TARGET'}]},
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'}, SLASH]}]},
             'effects': [{'op': 'PAOXIAO_DAMAGE'}]}]},
    # 协击：准备阶段选择一名其他角色；其回合的结束阶段可选择至多两名本回合
    # 成为过【杀】目标的角色，依次视为对其使用无距离限制的【杀】，然后摸X张
    # （X为本回合【杀】造成过的伤害总值，至多3）。
    'limited.zhangfei.xieji': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': True,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'XIEJI_PICK'}]},
            {'stage': 'TURN_END', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'XIEJI_READY', 'args': [OWNER, 'limited.zhangfei.xieji']},
                 {'op': 'XIEJI_HAS_TARGETS', 'args': []}]},
             'effects': [{'op': 'XIEJI'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]},
                 {'op': 'EQ', 'args': [
                     {'ref': 'event.payload.card_view.source_skill'},
                     'limited.zhangfei.xieji']}]},
             'effects': [{'op': 'XIEJI_CONTINUE'}]}]},

    # 限定/谋/谋徐晃 断粮：出牌阶段限一次，与一名其他角色谋弈；
    # 围城断粮视为对其使用无距离限制的【兵粮寸断】（判定区已有则改为获得其一张牌），
    # 擂鼓进军视为对其使用一张【决斗】。
    'limited.xuhuang.duanliang': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'DUANLIANG'}]},
    # 势迫：结束阶段，令一名体力值少于你的角色或所有判定区有【兵粮寸断】的
    # 其他角色依次选择交给你一张手牌或受到1点伤害；获得的牌可交给一名其他角色。
    'limited.xuhuang.shipo': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'SHIPO'}]},

    # 限定/谋/谋貂蝉 离间：出牌阶段限一次，选择至少两名其他角色并弃置X张牌
    # （X为角色数-2），然后他们依次对逆时针最近座次的另一名离间目标视为使用【决斗】。
    'limited.diaochan.lijian': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'min': 2, 'max': 3, 'other': True},
        'effects': [{'op': 'LIJIAN', 'allow_wushuang': True}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.payload.card_view.source_skill'},
                 'limited.diaochan.lijian']},
             'effects': [{'op': 'LIJIAN_CONTINUE'}]}]},
    # 闭月（官方 11.16 调整）：结束阶段，你可以摸X+1张牌并令一名其他角色弃置X张牌。
    'limited.diaochan.biyue': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'BIYUE'}]},

    # 限定/谋/谋马超 铁骑：使用【杀】指定其他角色为目标后，令其本回合非锁定技
    # 失效、不能使用【闪】响应，并与其谋弈（直取敌营/扰阵疲敌）。
    'limited.machao.tieqi': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]},
                 {'op': 'NE', 'args': [TARGET, OWNER]}]},
             'effects': [{'op': 'TIERQI'}]}]},
    # 马术：锁定技，计算与其他角色的距离-1。
    'limited.machao.mashu': {
        'queries': [{'property': 'distance', 'operation': 'ADD', 'value': -1}]},

    # 限定/谋/谋高顺 陷阵：出牌阶段限一次，选择一名其他角色，本阶段对其使用牌
    # 无距离限制；使用【杀】指定唯一目标后可与其拼点，赢则造成1点伤害、
    # 此杀无视防具且不计次数；拼点牌中的【杀】由你获得。
    'limited.gaoshun.xianzhen': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'XIANZHEN'}],
        'queries': [
            {'property': 'slash_distance_unlimited_against',
             'value': {'op': 'XIANZHEN_AGAINST', 'args': [
                 {'ref': 'owner'}, 'limited.gaoshun.xianzhen']}},
            {'property': 'trick_distance_unlimited_against',
             'value': {'op': 'XIANZHEN_AGAINST', 'args': [
                 {'ref': 'owner'}, 'limited.gaoshun.xianzhen']}}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]},
                 {'op': 'MOU_SINGLE_TARGET', 'args': []}]},
             'effects': [{'op': 'XIANZHEN_CONTEST'}]}]},
    # 禁酒：锁定技，【酒】只能当普通【杀】使用或打出；受到【酒】【杀】伤害
    # 调整为1；你的回合内其他角色不能使用【酒】。
    'limited.gaoshun.jinjiu': {
        'conversion': {'zones': ['HAND'], 'count': 1,
                       'names': ['酒'], 'outputs': ['杀'], 'category': '基本牌'},
        'queries': [
            {'property': 'turn_card_use_prohibited',
             'value': {'op': 'JINJIU_TURN_BAN', 'args': []}},
            {'property': 'self_card_use_prohibited',
             'value': {'op': 'JINJIU_SELF_BAN', 'args': []}}],
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': False,
             'when': {'op': 'EQ', 'args': [TARGET, OWNER]},
             'effects': [{'op': 'JINJIU_DAMAGE'}]}]},

    # 限定/谋/谋祝融 烈刃：使用杀指定唯一目标后可摸一张牌并与其拼点；
    # 若赢，此杀结算结束后可对另一名其他角色造成1点伤害。
    'limited.zhurong.lieren': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]},
                 {'op': 'MOU_SINGLE_TARGET', 'args': []},
                 {'op': 'NE', 'args': [TARGET, OWNER]}]},
             'effects': [{'op': 'LIEYIN'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]}]},
             'effects': [{'op': 'LIEYIN_DAMAGE'}]}]},
    # 巨象：锁定技，【南蛮入侵】对你无效；其他角色使用的【南蛮入侵】
    # 结算结束后你获得之；结束阶段若本回合未使用过则交给一名角色一张。
    'limited.zhurong.juxiang': {
        'queries': [{'property': 'prohibited_names', 'value': ['南蛮入侵']}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [NAME, '南蛮入侵']},
                 {'op': 'NE', 'args': [SOURCE, OWNER]}]},
             'effects': [{'op': 'JUXIANG_GAIN'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'NOT_USED_NAME_THIS_TURN', 'args': [OWNER, '南蛮入侵']},
                 {'op': 'JUXIANG_CARD_AVAILABLE', 'args': [OWNER]}]},
             'effects': [{'op': 'JUXIANG_GIVE'}]}]},

    # 限定/谋/谋郭嘉 天妒：转换技，出牌阶段开始时阳/阴交替。
    'limited.guoji.tiandu': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'TIANDU'}]},
    # 遗计：受到伤害后摸两张牌并可分给其他角色；每轮首次濒死时摸一张并可选交出。
    'limited.guoji.yiji': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [TARGET, OWNER]},
            {'op': 'GT', 'args': [{'ref': 'event.payload.final_amount'}, 0]}]},
        'effects': [{'op': 'YIJI'}],
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [TARGET, OWNER]},
                 {'op': 'YIJI_DYING_READY',
                  'args': [OWNER, 'limited.guoji.yiji']}]},
             'effects': [{'op': 'YIJI_DYING'}]}]},

    # 限定/谋/谋黄月英 集智：使用锦囊牌时摸一张牌，本回合这些牌不计入手牌上限。
    'limited.huangyueying.jizhi': {
        'stage': 'CARD_USING', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'EQ', 'args': [CATEGORY, '锦囊牌']}]},
        'effects': [{'op': 'JIZHI_TRICK'}],
        'queries': [{'property': 'hand_limit_exempt_cards',
                     'value': {'op': 'JIZHI_EXEMPT', 'args': [
                         OWNER, 'limited.huangyueying.jizhi']}}]},
    # 奇才：使用锦囊牌无距离限制；出牌阶段限一次，将一张装备牌置入一名
    # 角色的装备区并令其获得三枚“奇”，其获得的普通锦囊牌须交给你。
    'limited.huangyueying.qicai': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': False},
        'effects': [{'op': 'QICAI_EQUIP'}],
        'queries': [{'property': 'trick_distance_unlimited', 'value': True}],
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'ALWAYS', 'args': []},
             'effects': [{'op': 'QICAI_CATCH'}]}]},

    # 限定/谋/谋韩当 弓骑：攻击范围+4；出牌阶段开始摸一张牌，可弃一张牌
    # 令本阶段其他角色只能以同色手牌或虚拟牌响应你的牌。
    'limited.handang.gongqi': {
        'queries': [{'property': 'attack_range', 'operation': 'ADD', 'value': 4}],
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'GONGQI_DISCARD'}],
        'blocked_opponent_responses': {
            'owner_when': {'op': 'GONGQI_ACTIVE',
                           'args': [OWNER, 'limited.handang.gongqi']},
            'responder_hand_color': {'op': 'GONGQI_COLOR', 'args': [
                OWNER, 'limited.handang.gongqi']},
            'operation': 'ANY'}},
    # 解烦：出牌阶段限一次，指定一名角色并选择一项；背水则此技能失效
    # 直至你造成伤害，并依次执行其余选项。
    'limited.handang.jiefan': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': False},
        'effects': [{'op': 'JIEFAN'}],
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'JIEFAN_RESTORE'}]}]},

    # 限定/谋/谋黄盖 苦肉：出牌阶段开始可交给其他角色一张牌并失去体力
    # （桃/酒失去2点）；每失去1点体力后获得2点护甲。
    'limited.huangai.kurou': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'KUROU_READY', 'args': [OWNER]},
        'choice_target': {'other': True},
        'effects': [{'op': 'KUROU'}],
        'listeners': [
            {'stage': 'AFTER_LOSE_HP', 'optional': False,
             'when': {'op': 'EQ', 'args': [TARGET, OWNER]},
             'effects': [{'op': 'KUROU_ARMOR'}]}]},
    # 诈降：锁定技，回合内使用的前X张牌无距离和次数限制且不可被响应，
    # 摸牌阶段多摸X张（X为已损失体力值）。
    'limited.huangai.zhaxiang': {
        'queries': [{'property': 'turn_card_use_exempt',
                     'value': {'op': 'ZHAXIANG_COUNT', 'args': [
                         OWNER, 'limited.huangai.zhaxiang']}}],
        'listeners': [
            {'stage': 'DRAW_MODIFY', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [TARGET, OWNER]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.reason'},
                                       'phase_draw']}]},
             'effects': [{'op': 'ZHAXIANG_DRAW'}]}]},

    # 限定/谋/谋甄姬 洛神：准备阶段，自一名角色开始X名其他角色各展示一张手牌；
    # 获得黑色牌（本回合不计入手牌上限），可使用其中一张红色牌，
    # 然后弃置剩余展示牌。
    'limited.zhenji.luoshen': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'LUOSHEN'}],
        'queries': [{'property': 'hand_limit_exempt_cards',
                     'value': {'op': 'LUOSHEN_EXEMPT', 'args': [
                         OWNER, 'limited.zhenji.luoshen']}}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'LUOSHEN_CONTINUE'}]}]},
    # 倾国：黑色手牌当【闪】；攻击范围内包含你的角色回合开始时，可令其
    # 本回合不能使用本回合获得的非伤害牌，直到其使用伤害牌指定你为目标。
    'limited.zhenji.qingguo': {
        'conversion': {'zones': ['HAND'], 'count': 1,
                       'color': 'black', 'outputs': ['闪']},
        'listeners': [
            {'stage': 'TURN_START', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [SOURCE, OWNER]},
                 {'op': 'IN_ATTACK_RANGE', 'args': [SOURCE, OWNER]}]},
             'effects': [{'op': 'QINGGUO_BLOCK'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'EQ', 'args': [TARGET, OWNER]},
             'effects': [{'op': 'QINGGUO_LIFT'}]}]},

    # 限定/谋/谋赵云 龙胆：一级【杀】当【闪】、【闪】当【杀】；二级可将一张
    # 基本牌当本回合未以此法使用过的基本牌使用或打出。均摸一张牌。
    'limited.zhaoyun.longdan': {
        'conversion': {'zones': ['HAND', 'EQUIPMENT'], 'count': 1,
                       'categories': ['基本牌'],
                       'name_map': {'杀': '闪', '火杀': '闪', '雷杀': '闪',
                                    '闪': '杀'},
                       'outputs': ['杀', '闪', '桃', '酒'],
                       'awakened_when': {'op': 'LONGDAN_AWAKENED', 'args': [
                           OWNER, 'limited.zhaoyun.longdan']},
                       'tier_outputs': {'op': 'LONGDAN_OUTPUTS', 'args': [
                           OWNER, 'limited.zhaoyun.longdan']},
                       'track_used': True},
        'listeners': [
            {'stage': 'CARD_USING', 'optional': False,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.payload.card_view.source_skill'},
                 'limited.zhaoyun.longdan']},
             'effects': [{'op': 'LONGDAN_DRAW'}]},
            {'stage': 'AFTER_RESPONSE', 'optional': False,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.payload.card_view.source_skill'},
                 'limited.zhaoyun.longdan']},
             'effects': [{'op': 'LONGDAN_DRAW'}]}]},
    # 积著：觉醒技，结束阶段若本回合造成过至少2点伤害或本局有角色
    # 进入过濒死，龙胆升为二级。
    'limited.zhaoyun.jizhu': {
        'stage': 'PHASE_START_FINISH', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'OR', 'args': [
                {'op': 'GE', 'args': [
                    {'op': 'TURN_DAMAGE_DEALT_TOTAL', 'args': [OWNER]}, 2]},
                {'op': 'ANY_DYING_THIS_MATCH', 'args': []}]}]},
        'effects': [{'op': 'AWAKEN_LONGDAN'}]},

    # 限定/谋/谋黄忠 烈弓：使用/打出牌或成为其他角色用牌目标后记录花色；
    # 使用杀指定唯一目标后可展示牌堆顶X张（X=记录花色数-1），同花色每张
    # 令此杀伤害+1且目标不能用记录花色响应，结算结束后清除记录；
    # 出牌阶段限一次，可将记录花色的所有手牌当作无次数限制的杀使用，
    # 然后摸等同于其造成伤害值的牌（至多4）。
    'limited.huangzhong.liegong': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'condition': {'op': 'LIEGONG_ACTIVE_READY',
                      'args': [OWNER, 'limited.huangzhong.liegong']},
        'effects': [{'op': 'LIEGONG_ACTIVE'}],
        'listeners': [
            {'stage': 'CARD_USING', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'LIEGONG_RECORD'}]},
            {'stage': 'AFTER_RESPONSE', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'LIEGONG_RECORD'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [TARGET, OWNER]},
                 {'op': 'NE', 'args': [SOURCE, OWNER]}]},
             'effects': [{'op': 'LIEGONG_RECORD'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]},
                 {'op': 'MOU_SINGLE_TARGET', 'args': []},
                 {'op': 'LIEGONG_REVEAL_READY', 'args': [
                     OWNER, 'limited.huangzhong.liegong']}]},
             'effects': [{'op': 'LIEGONG_REVEAL'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]}]},
             'effects': [{'op': 'LIEGONG_CLEAR'},
                         {'op': 'LIEGONG_ACTIVE_DRAW'}]}]},

    # 限定/谋/谋诸葛亮 火计：造成非属性伤害改为火焰伤害；出牌阶段限一次
    # 对一名其他角色造成1点伤害；回合开始时若已对其他角色造成至少X点
    # 火焰伤害（X为游戏人数）则使命成功，失去火计/看破并获得观星/空城；
    # 进入濒死则使命失败并失去火计/看破。
    'limited.zhugeliang.huoji': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'HUOJI_DAMAGE'}],
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'HUOJI_CONVERT'}]},
            {'stage': 'TURN_START', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'HUOJI_SUCCESS_READY', 'args': [
                     OWNER, 'limited.zhugeliang.huoji']}]},
             'effects': [{'op': 'HUOJI_SUCCESS'}]},
            {'stage': 'DYING_ENTER', 'optional': False,
             'when': {'op': 'EQ', 'args': [TARGET, OWNER]},
             'effects': [{'op': 'HUOJI_FAIL'}]}]},
    # 看破：每轮开始记录至多两个牌名（不与上次相同，每局最多四个）；
    # 其他角色使用记录牌名的牌时，可移除该牌名令此牌无效并摸两张牌。
    'limited.zhugeliang.kanpo': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': True,
             'when': {'op': 'KANPO_ROUND_READY',
                      'args': [OWNER, 'limited.zhugeliang.kanpo']},
             'effects': [{'op': 'KANPO_RECORD'}]},
            {'stage': 'CARD_USING', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [SOURCE, OWNER]},
                 {'op': 'KANPO_HAS_NAME', 'args': [
                     OWNER, 'limited.zhugeliang.kanpo', NAME]}]},
             'effects': [{'op': 'KANPO_NEGATE'}]}]},
    # 观星：回合内限两次，准备/出牌/结束阶段可观看牌堆顶X张并选择
    # 使用其中一张或以任意顺序放回牌堆顶/底。
    'limited.zhugeliang.guanxing': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': True,
             'limit': 2, 'limit_scope': 'TURN',
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'GUANXING2'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'limit': 2, 'limit_scope': 'TURN',
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'GUANXING2'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'limit': 2, 'limit_scope': 'TURN',
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'GUANXING2'}]}]},
    # 空城：锁定技，受到伤害时判定；点数不大于观星数则观星数-1且伤害-1，
    # 否则伤害+1。
    'limited.zhugeliang.kongcheng': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': False,
             'when': {'op': 'EQ', 'args': [TARGET, OWNER]},
             'effects': [{'op': 'KONGCHENG'}]}]},
}
