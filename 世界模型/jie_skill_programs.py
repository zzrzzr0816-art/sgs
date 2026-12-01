"""界限突破系列技能程序。新增技能只在这里追加，不改共享内核。"""

PROGRAMS = {
    # 界廖化 当先：锁定技，回合开始时从弃牌堆获得一张【杀】并执行一个额外的
    # 出牌阶段。
    'boundary.liaohua.dangxian': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': False,
             'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'world.turn_state.actor'}, {'ref': 'owner'}]},
             'effects': [{'op': 'DANGXIAN'}]},
            {'stage': 'PHASE_END', 'optional': False,
             'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [1, 1]},
             'effects': [{'op': 'DANGXIAN_RESET'}]},
        ],
    },
    # 界廖化 伏枥：限定技，濒死时回复体力至X（X为其他存活角色数）；
    # 若为全场唯一最高体力，无法使用或打出手牌直到下个回合结束。
    'boundary.liaohua.fuli': {
        'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': True,
             'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.target'}, {'ref': 'owner'}]},
             'effects': [{'op': 'FULI'}]},
        ],
    },

    # 界简雍 巧说：出牌阶段，与一名角色拼点；赢则下一张基本/锦囊可多/少选
    # 目标且无距离；没赢则结束此阶段且本回合锦囊牌不计入手牌数。
    'boundary.jianyong.qiaoshuo': {
        'active': True,
        'target': {'other': True, 'requires_hand': True},
        'effects': [{'op': 'QIAOSHUO_JIE'}],
        'queries': [{'property': 'hand_limit_exempt_categories',
                     'value': ['锦囊牌'],
                     'when': {'op': 'AND', 'args': [
                         {'op': 'EQ', 'args': [{'ref': 'owner'},
                                               {'ref': 'world.turn_state.actor'}]},
                         {'op': 'JIANYONG_EXEMPT'}]}}],
    },

    # 界孙鲁班 谮毁：当你使用杀/普通锦囊指定唯一目标时，可指定另一名合法角色，
    # 其选择获得你一张牌后被替换为使用者，或令其也成为目标。
    'boundary.sunluban.zenghui': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'limit': 1, 'limit_scope': 'PHASE',
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'OR', 'args': [
                     {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                           ['杀', '火杀', '雷杀']]},
                     {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.category'},
                                           '锦囊牌']}]}]},
             'effects': [{'op': 'ZENGHUI_JIE'}]},
        ],
    },
    # 界孙鲁班 骄矜：受到其他角色造成的伤害时，可以弃一张装备牌防止此伤害，
    # 并获得造成此伤害的牌。
    'boundary.sunluban.jiaojin': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [
                     {'op': 'EQUIPMENT_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
             'choice_cards': {'zones': ['EQUIPMENT'], 'min': 1, 'max': 1},
             'effects': [{'op': 'DISCARD_SELECTED'},
                         {'op': 'JIAOJIN_JIE'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [1, 1]},
             'effects': [{'op': 'JIAOJIN_JIE_GAIN'}]},
        ],
    },

    # 烈弓：杀 可按点数距离选目标（查询），指定目标后按条件禁闪/伤害+1/非锁定技失效。
    'boundary.huangzhong.liegong': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'USED_CARD_IS_SLASH'}, 'effects': [{'op': 'LIEGONG_MARK'}]},
            {'stage': 'TURN_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'LIEGONG_RESTORE'}]},
        ],
        'queries': [{'property': 'slash_rank_distance', 'value': True}],
    },
    # 摸牌阶段，可以少摸任意张牌并获得等量的其他角色各一张手牌。
    'jie.zhangliao.tuxi': {
        'stage': 'PHASE_START_DRAW', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'TUXI_DRAW_REPLACE'}],
    },
    # 当你受到伤害后，你可以获得对你造成伤害的牌并摸一张牌。
    'jie.caocao.jianxiong': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
        'effects': [
            {'op': 'GAIN_DAMAGE_SUBCARDS'},
            {'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1},
        ],
    },
    # 出牌阶段对每名角色限一次，可以失去1点体力或弃置一张武器牌，
    # 对攻击范围内的一名其他角色造成1点伤害。
    'jie.dianwei.qiangxi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE', 'limit_per_target': True,
        'cards': {'zones': ['EQUIPMENT'], 'min': 0, 'max': 1, 'categories': ['武器']},
        'target': {'other': True, 'in_attack_range': True},
        'effects': [
            {'op': 'IF', 'condition': {'op': 'GT', 'args': [{'op': 'SELECTED_COUNT'}, 0]},
             'then': [{'op': 'DISCARD_SELECTED'}],
             'else': [{'op': 'LOSE_HP', 'target': {'ref': 'owner'}, 'amount': 1}]},
            {'op': 'DAMAGE', 'source': {'ref': 'owner'}, 'target': {'ref': 'args.target'}, 'amount': 1},
        ],
    },
    # 结束阶段，若此回合场上因使用或打出置入弃牌堆的牌数不小于你的体力值，可以摸两张牌。
    'jie.guohuai.jingce': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'GE', 'args': [{'op': 'TURN_DISCARD_COUNT'},
                                  {'op': 'HP', 'args': [{'ref': 'owner'}]}]}]},
        'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 2}],
    },
    # 出牌阶段限一次，弃置任意张牌，然后摸等量的牌；
    # 若以此法弃置了所有手牌，则额外摸一张牌。
    'jie.sunquan.zhiheng': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 'AVAILABLE'},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [
            {'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': {'op': 'SELECTED_COUNT'}},
            {'op': 'IF', 'condition': {'op': 'SELECTED_ALL_OF_ZONE', 'args': ['手牌']},
             'then': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}]},
        ],
    },
    # 结束阶段，你可以交给一名其他角色一张牌，令其选择一项：
    # 1. 保留一张手牌和一张装备区的牌，然后弃置其余的牌；2. 令你摸三张牌。
    'boundary.yujin.jieyue': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'choice_cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'choice_target': {'living': True, 'other': True},
        'effects': [
            {'op': 'TRANSFER_SELECTED', 'player': {'ref': 'args.target'}},
            {'op': 'JIEYUE_RESOLVE'},
        ],
    },
    # 锁定技，摸牌阶段多摸一张牌；手牌上限等于体力上限。
    'boundary.zhouyu.yingzi': {
        'queries': [{'property': 'hand_limit', 'operation': 'SET',
                     'value': {'op': 'OWNER_MAX_HP'}}],
        'stage': 'DRAW_MODIFY', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'EQ', 'args': [{'ref': 'event.payload.reason'}, 'phase_draw']}]},
        'effects': [{'op': 'EVENT_ADD', 'field': 'count', 'value': 1}],
    },
    # 出牌阶段限一次，展示一张手牌交给一名其他角色，其展示所有手牌并弃置同花色牌，
    # 或失去1点体力。
    'boundary.zhouyu.fanjian': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1},
        'target': {'other': True},
        'effects': [{'op': 'JIE_FANJIAN'}],
    },
    # 你可以将一张红色牌当【杀】使用或打出；你使用方块【杀】无距离限制。
    'boundary.guanyu.wusheng': {
        'conversion': {'zones': ['HAND', 'EQUIPMENT'], 'count': 1, 'color': 'red',
                       'outputs': ['杀'],
                       'attribute_policy': {'suit_policy': 'INHERIT_SINGLE',
                                            'rank_policy': 'UNRESOLVED',
                                            'color_policy': 'MATERIAL_COLOR_AGREEMENT'}},
        'queries': [{'property': 'slash_distance_unlimited_suits', 'value': ['diamond']}],
    },
    # 出牌阶段限一次，弃置一张牌并令一名其他角色展示一张手牌：
    # 黑色——其本回合非锁定技失效且不能使用或打出手牌，你对其红桃【杀】伤害+1；
    # 红色——你获得此牌，然后你可令其回复1点体力。
    'boundary.guanyu.yijue': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'target': {'other': True},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'YIJUE_REVEAL'}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.suit'}, 'heart']},
                 {'op': 'EQ', 'args': [{'op': 'MARK', 'args': [
                     {'ref': 'event.target'}, 'yijue']}, 1]}]},
             'effects': [{'op': 'USE_DAMAGE_BONUS', 'value': 1}]},
        ],
    },
    # 出牌阶段限一次，弃一张手牌或将一张装备牌置入一名男性角色装备区；
    # 你们中体力较高的角色摸一张牌，体力较低的角色回复1点体力。
    'boundary.sunshangxiang.jieyin': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'target': {'male': True, 'other': True},
        'effects': [{'op': 'JIE_JIEYIN'}],
    },
    # 当你失去装备区里的一张牌时，你可以摸两张牌。
    'boundary.sunshangxiang.xiaoji': {
        'stage': 'AFTER_CARD_MOVE', 'optional': True,
        'when': {'op': 'GT', 'args': [{'op': 'LOST_EQUIPMENT_COUNT',
                                       'args': [{'ref': 'owner'}]}, 0]},
        'repeat': {'op': 'LOST_EQUIPMENT_COUNT', 'args': [{'ref': 'owner'}]},
        'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 2}],
    },
    # 当你受到1点伤害后，你可以摸两张牌，然后可以将至多两张手牌交给一至两名其他角色。
    'boundary.guojia.yiji': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
        'repeat': {'ref': 'event.payload.final_amount'},
        'effects': [{'op': 'JIE_YIJI'}],
    },
    # 出牌阶段限一次，你可以弃置一张牌，然后失去1点体力。
    'boundary.huangai.kurou': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'LOSE_HP', 'target': {'ref': 'owner'}, 'amount': 1}],
    },
    # 锁定技，当你失去1点体力后，你摸三张牌；若此时在你的出牌阶段内，
    # 你本回合使用红色【杀】无距离限制且不能被【闪】响应，且可以多使用一张【杀】。
    'boundary.huangai.zhaxiang': {
        'stage': 'AFTER_LOSE_HP', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'GT', 'args': [{'ref': 'event.payload.amount'}, 0]}]},
        'effects': [{'op': 'ZHAXIANG_LOSE_HP'}],
        'queries': [{'property': 'slash_distance_unlimited',
                     'when': {'op': 'MARK', 'args': [{'ref': 'owner'}, 'active']},
                     'value': True}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.color'}, 'red']},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'MARK', 'args': [{'ref': 'owner'}, 'active']}]},
             'effects': [{'op': 'TARGET_FLAG', 'field': 'no_dodge', 'value': True}]},
        ],
    },
    # 锁定技，你使用【杀】无次数限制；你出牌阶段使用过【杀】后，此阶段使用【杀】无距离限制。
    'boundary.zhangfei.paoxiao': {
        'queries': [
            {'property': 'slash_limit', 'operation': 'SET', 'value': None},
            {'property': 'slash_distance_unlimited',
             'when': {'op': 'MARK', 'args': [{'ref': 'owner'}, 'used']}, 'value': True}],
        'listeners': [
            {'stage': 'CARD_USE_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]}]},
             'effects': [{'op': 'PAOXIAO_MARK'}]},
        ],
    },
    # 锁定技，出牌阶段你使用的【杀】被【闪】抵消后，本阶段下一张【杀】的目标本回合
    # 非锁定技失效，此【杀】不可被响应且伤害+1；造成伤害后若目标未死亡，你失去1点体力。
    'boundary.zhangfei.liyong': {
        'listeners': [
            {'stage': 'SLASH_DODGED', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'LIYONG_ARM'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'MARK', 'args': [{'ref': 'owner'}, 'armed']}]},
             'effects': [{'op': 'LIYONG_STRIKE'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'LIYONG_PENALTY'}]},
        ],
    },
    # 当你使用【杀】指定一个目标后，你可令其本回合非锁定技失效，然后你进行判定，
    # 除非该角色弃置与结果花色相同的一张牌，否则不能使用【闪】响应此【杀】。
    'boundary.machao.tieqi': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                  ['杀', '火杀', '雷杀']]}]},
        'effects': [{'op': 'JIE_TIEQI'}],
    },
    # 锁定技，你使用的【杀】需两张【闪】才能抵消；与你【决斗】的角色每次需打出两张【杀】。
    'boundary.lvbu.wushuang': {
        'queries': [{'property': 'slash_response_count', 'value': 2},
                    {'property': 'duel_response_count', 'value': 2}],
    },
    # 当你使用【杀】对一名其他角色造成伤害后，你可获得其区域里的一张牌；
    # 非装备牌令其摸一张，装备牌则视为你对其指定的另一名角色使用一张【决斗】。
    'boundary.lvbu.liyu': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'GT', 'args': [{'ref': 'event.payload.final_amount'}, 0]},
            {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                  ['杀', '火杀', '雷杀']]}]},
        'effects': [{'op': 'LIYU_GAIN'}],
    },
    # 结束阶段，你可以摸一张牌。若你没有手牌，则改为摸两张牌。
    'boundary.diaochan.biyue': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'IF',
                     'condition': {'op': 'EQ', 'args': [
                         {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]},
                     'then': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 2}],
                     'else': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}]}],
    },
    # 出牌阶段限一次，你可弃置一张牌并依次选择两名其他男性角色，
    # 视为后者对前者使用一张【决斗】。
    'boundary.diaochan.lijian': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'target': {'count': 2, 'other': True, 'male': True},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'JIE_LIJIAN'}],
    },
    # 当你使用锦囊牌时，你可以摸一张牌。本回合你以此法获得的牌不计入手牌数。
    'boundary.huangyueying.jizhi': {
        'stage': 'CARD_USING', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.category'}, '锦囊牌']},
            {'op': 'NOT_IN', 'args': [{'ref': 'event.payload.name'},
                                      ['乐不思蜀', '兵粮寸断', '闪电']]}]},
        'effects': [
            {'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1},
            {'op': 'MODIFIER', 'property': 'hand_limit', 'operation': 'ADD', 'value': 1,
             'expires': 'TURN_END', 'player': {'ref': 'owner'}}],
    },
    # 锁定技，你使用锦囊牌无距离限制，且你回合内使用的第一张锦囊牌不能被响应。
    'boundary.huangyueying.qicai': {
        'queries': [{'property': 'trick_distance_unlimited', 'value': True}],
        'listeners': [
            {'stage': 'CARD_USE_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.category'}, '锦囊牌']}]},
             'effects': [{'op': 'JIE_QICAI'}]}],
    },
    # 准备阶段，你可以观看牌堆顶的五张牌（存活人数小于4时改为三张），
    # 然后以任意顺序放回牌堆顶或牌堆底。若均放至牌堆底，结束阶段可再进行一次。
    'boundary.zhugeliang.guanxing': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'GUANXING'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'MARK', 'args': [{'ref': 'owner'}, 'all_bottom']}]},
             'effects': [{'op': 'GUANXING'}]}],
    },
    # 锁定技，若你没有手牌，则你不能被选择为【杀】或【决斗】的目标。
    'boundary.zhugeliang.kongcheng': {
        'queries': [{'property': 'prohibited_names',
                     'when': {'op': 'EQ', 'args': [
                         {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]},
                     'value': ['杀', '火杀', '雷杀', '决斗']}],
    },
    # 当一张锦囊牌对你生效时，若你是此牌唯一目标，你可以将任意张手牌
    # 扣置于武将牌上，此回合结束后你获得这些牌。
    'boundary.luxun.qianxun': {
        'listeners': [
            {'stage': 'TARGET_EFFECT_BEGIN', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.current_target'},
                                       {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.category'}, '锦囊牌']},
                 {'op': 'EQ', 'args': [{'op': 'LEN', 'args': [
                     {'ref': 'event.payload.targets'}]}, 1]}]},
             'effects': [{'op': 'QIANXUN_SET_ASIDE'}]},
            {'stage': 'TURN_END', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'QIANXUN_RETURN'}]}],
    },
    # 当你失去最后的手牌时，你可以令至多X名角色各摸一张牌（X为此次失去的手牌数）。
    'boundary.luxun.lianying': {
        'stage': 'AFTER_CARD_MOVE', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'GT', 'args': [{'op': 'LOST_HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]},
            {'op': 'EQ', 'args': [{'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
        'effects': [{'op': 'LIANYING_DISTRIBUTE'}],
    },
    # 当你受到1点伤害后，你可以进行判定：红色，你对伤害来源造成1点伤害；
    # 黑色，你弃置其一张牌。
    'boundary.xiahoudun.ganglie': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
        'effects': [{'op': 'JIE_GANGLIE'}],
    },
    # 每回合限一次，当你于摸牌阶段外获得牌后，你可将任意张手牌扣置于武将牌上；
    # 下个任意角色的回合结束时，将这些牌交给其他角色；若交出的牌大于一张，你摸一张牌。
    'boundary.xiahoudun.qingjian': {
        'stage': 'AFTER_CARD_MOVE', 'optional': True,
        'limit': 1, 'limit_scope': 'TURN',
        'when': {'op': 'AND', 'args': [
            {'op': 'GT', 'args': [{'op': 'GAINED_CARD_COUNT', 'args': [{'ref': 'owner'}]}, 0]},
            {'op': 'NE', 'args': [{'ref': 'world.phase_state.phase'}, 'DRAW']}]},
        'effects': [{'op': 'QINGJIAN_SET_ASIDE'}],
        'listeners': [
            {'stage': 'TURN_END', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'QINGJIAN_DUE'}, 'effects': [{'op': 'QINGJIAN_GIVE'}]}],
    },
    # 当你受到伤害时，你可以弃置一张红桃手牌防止此伤害并选择一名其他角色，
    # 然后选择一项：1.令其受到伤害来源造成的1点伤害，然后摸X张（X为其已损失体力值，至多5）；
    # 2.令其失去1点体力，然后其获得你弃置的牌。
    'boundary.xiaoqiao.tianxiang': {
        'stage': 'DAMAGE_RECEIVING', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'GT', 'args': [{'op': 'HEART_HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
        'choice_cards': {'zones': ['HAND'], 'min': 1, 'max': 1, 'suit': 'heart'},
        'effects': [{'op': 'JIE_TIANXIANG'}],
    },
    # 锁定技，你的黑桃牌只能当做红桃牌；当一张判定牌生效前，
    # 若此判定牌为红桃，你将判定结果改为由你指定的一种花色。
    'boundary.xiaoqiao.hongyan': {
        'card_properties': [{'property': 'suit', 'from': 'spade', 'to': 'heart'}],
        'listeners': [
            {'stage': 'JUDGMENT_RESULT', 'optional': False,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.payload.final_attributes.suit'}, 'heart']},
             'effects': [{'op': 'JIE_HONGYAN'}]}],
    },
    # 出牌阶段，你可以将任意手牌交给一名本阶段未获得过“仁德”牌的其他角色。
    # 当你于本阶段给出第二张“仁德”牌时，可视为使用一张基本牌。
    'boundary.liubei.rende': {
        'active': True,
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 'AVAILABLE'},
        'target': {'other': True, 'exclude_phase_recipients': True},
        'effects': [{'op': 'TRANSFER_SELECTED', 'player': {'ref': 'args.target'}}],
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.skill'}, {'ref': 'skill_id'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]}]},
             'effects': [
                 {'op': 'RENDE_TRACK'},
                 {'op': 'COUNTER_ADD', 'counter': 'cards_given', 'scope': 'PHASE',
                  'value': {'op': 'LOST_HAND_COUNT', 'args': [{'ref': 'owner'}]}}]},
            {'stage': 'COUNTER_CHANGED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.skill'}, {'ref': 'skill_id'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.counter'}, 'cards_given']},
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [2, {'ref': 'event.payload.old'}]},
                 {'op': 'GE', 'args': [{'ref': 'event.payload.new'}, 2]}]},
             'effects': [{'op': 'OPEN_VIRTUAL_CARD_CHOICE',
                          'allowed_names': ['杀', '火杀', '雷杀', '桃', '酒']}]},
        ],
    },
    # 摸牌阶段，先亮出牌堆顶三张牌，然后可改为获得其中基本牌、武器牌和【决斗】，
    # 且你造成【杀】和【决斗】的伤害+1，持续一轮。
    'boundary.xuchu.luoyi': {
        'stage': 'PHASE_START_DRAW', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'JIE_LUOYI', 'count': 3}],
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'ROUND_DAMAGE_BONUS',
                          'names': ['杀', '火杀', '雷杀', '决斗']}]}],
    },
    # 你可以将一张【杀】当【闪】、【闪】当【杀】使用或打出。
    # 你以此法使用的【杀】不计入次数且无次数限制。
    'boundary.zhaoyun.longdan': {
        'conversion': {'zones': ['HAND', 'EQUIPMENT'], 'count': 1,
                       'name_map': {'杀': '闪', '火杀': '闪', '雷杀': '闪', '闪': '杀'},
                       'outputs': ['杀', '闪'], 'quota_exempt': True},
    },
    # 当你于回合外使用或打出手牌时，你可以摸一张牌。
    'boundary.zhaoyun.yajiao': {
        'listeners': [
            {'stage': stage, 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'world.turn_state.actor'}, {'ref': 'owner'}]},
                 {'op': 'ALL_SUBCARDS_IN_HAND', 'args': [
                     {'ref': 'event.payload.subcards'}, {'ref': 'owner'}]}]},
             'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}]}
            for stage in ('CARD_USE_DECLARE', 'PLAY_DECLARE')],
    },
    # 准备阶段，你可以进行判定，若结果为：1.黑色，你获得此牌，然后你可以重复此流程；
    # 2.红色，你获得此牌，然后结束此流程。
    'boundary.zhenji.luoshen': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'JIE_LUOSHEN'}],
    },
    # 你使用或打出【闪】时，可以令一名其他角色进行判定，若结果为：黑桃，
    # 你对其造成2点雷电伤害；梅花，你回复1点体力，并对其造成1点雷电伤害。
    'boundary.zhangjiao.leiji': {
        'listeners': [
            {'stage': stage, 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.name'}, '闪']}]},
             'choice_target': {'living': True, 'other': True},
             'effects': [{'op': 'JIE_LEIJI'}]}
            for stage in ('CARD_USING', 'CARD_PLAYING')],
    },
    # 你可以做出如下选择：1.跳过判定阶段和摸牌阶段；2.跳过出牌阶段；
    # 3.跳过弃牌阶段并失去1点体力。你每选择一项，便视为使用一张无视距离和防具的【杀】。
    'boundary.xiahouyuan.shensu': {
        'listeners': [
            {'stage': 'PHASE_START_JUDGE', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'choice_target': {'living': True, 'other': True},
             'effects': [
                 {'op': 'USE_DECLARED_VIRTUAL_CARD', 'name': '杀',
                  'target': {'ref': 'args.target'},
                  'authorized_stage': 'PHASE_START_JUDGE', 'ignore_limit': False,
                  'ignore_distance': True, 'ignore_armor': True},
                 {'op': 'SKIP_CURRENT_PHASE', 'player': {'ref': 'owner'}},
                 {'op': 'SKIP_PHASE', 'player': {'ref': 'owner'}, 'phase': 'DRAW'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'choice_target': {'living': True, 'other': True},
             'effects': [
                 {'op': 'USE_DECLARED_VIRTUAL_CARD', 'name': '杀',
                  'target': {'ref': 'args.target'},
                  'authorized_stage': 'PHASE_START_PLAY', 'ignore_limit': False,
                  'ignore_distance': True, 'ignore_armor': True},
                 {'op': 'SKIP_CURRENT_PHASE', 'player': {'ref': 'owner'}}]},
            {'stage': 'PHASE_START_DISCARD', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'choice_target': {'living': True, 'other': True},
             'effects': [
                 {'op': 'USE_DECLARED_VIRTUAL_CARD', 'name': '杀',
                  'target': {'ref': 'args.target'},
                  'authorized_stage': 'PHASE_START_DISCARD', 'ignore_limit': False,
                  'ignore_distance': True, 'ignore_armor': True},
                 {'op': 'LOSE_HP', 'target': {'ref': 'owner'}, 'amount': 1},
                 {'op': 'SKIP_CURRENT_PHASE', 'player': {'ref': 'owner'}}]},
        ],
    },
    # 出牌阶段限一次，你可以观看牌堆底的一张牌，然后交给任意角色。
    'boundary.yiji.jijie': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'JIJIE'}],
    },
    # 当一名角色进入濒死状态或你交给一名其他角色牌时，你可以令其摸一张牌。
    'boundary.yiji.jiyuan': {
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': True,
             'when': {'op': 'LIVING', 'args': [{'ref': 'event.target'}]},
             'effects': [{'op': 'DRAW', 'player': {'ref': 'event.target'}, 'count': 1}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': {'op': 'JIYUAN_GIVE'},
             'effects': [{'op': 'DRAW', 'player': {'op': 'JIYUAN_RECIPIENT'}, 'count': 1}]},
        ],
    },
    # 当你使用【杀】指定一个目标后，你可以将其至多X张牌扣置于其武将牌上（X为其体力值），
    # 当前回合结束后其获得这些牌。你使用【杀】对手牌数与装备数均不大于你的角色造成伤害时，此伤害+1。
    'boundary.xusheng.pojun': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'USED_CARD_IS_SLASH'}]},
             'effects': [{'op': 'POJUN_SET_ASIDE'}]},
            {'stage': 'TURN_END', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'POJUN_RETURN'}]},
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'IN', 'args': [{'op': 'DAMAGE_CARD_NAME'}, ['杀', '火杀', '雷杀']]},
                 {'op': 'GE', 'args': [
                     {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]},
                     {'op': 'HAND_COUNT', 'args': [{'ref': 'event.target'}]}]},
                 {'op': 'GE', 'args': [
                     {'op': 'EQUIPMENT_COUNT', 'args': [{'ref': 'owner'}]},
                     {'op': 'EQUIPMENT_COUNT', 'args': [{'ref': 'event.target'}]}]}]},
             'effects': [{'op': 'EVENT_ADD', 'field': 'amount', 'value': 1}]},
        ],
    },
    # 当你一次获得一名其他角色两张或更多的牌后，你可以令其摸一张牌；
    # 当你受到1点伤害后，你可以令伤害来源选择一项：1.交给你一张手牌；2.失去1点体力。
    'boundary.fazheng.enyuan': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': {'op': 'GE', 'args': [{'op': 'ENYUAN_GAIN_COUNT'}, 2]},
             'effects': [{'op': 'ENYUAN_GAIN_DRAW'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [{'ref': 'event.payload.final_amount'}, 0]}]},
             'effects': [{'op': 'ENYUAN_HURT'}]},
        ],
    },
    # 摸牌阶段，你可以改为令一名其他角色摸两张牌，然后除非该角色对其攻击范围内
    # 你选择的另一名角色使用一张【杀】，否则你获得其两张牌。
    'boundary.fazheng.xuanhuo': {
        'stage': 'PHASE_START_DRAW', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'XUANHUO_RESOLVE'}],
    },
    # 你可以将两张手牌当【杀】使用或打出；当你于出牌阶段内以此法使用的【杀】造成伤害后，
    # 你获得“武圣”和“咆哮”，直到回合结束。
    'boundary.guanxingzhangbao.fuhun': {
        'conversion': {'zones': ['HAND'], 'count': 2, 'outputs': ['杀']},
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'world.phase_state.phase'}, 'PLAY']},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.source_skill'},
                                       {'ref': 'skill_id'}]}]},
             'effects': [{'op': 'FUHUN_GAIN',
                          'skills': ['boundary.界关兴张苞.skill_2',
                                     'boundary.界关兴张苞.skill_3']}]},
            {'stage': 'TURN_END', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'owner'},
                                           {'ref': 'world.turn_state.actor'}]},
             'effects': [{'op': 'FUHUN_EXPIRE'}]},
        ],
    },
    # 摸牌阶段，你可以多摸三张牌。若如此做，本回合你无法对体力值小于你的角色使用【杀】。
    'boundary.liubiao.zishou': {
        'stage': 'PHASE_START_DRAW', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'ZISHOU', 'count': 3}],
        'queries': [{'property': 'slash_target_hp_prohibited',
                     'when': {'op': 'MARK', 'args': [{'ref': 'owner'}, 'zishou']},
                     'value': {'op': 'LOWER_HP_LIVING'}}],
    },
    # 锁定技，你的手牌上限+3。准备阶段，若你的手牌数不小于你的体力值，
    # 则你本回合使用【杀】无次数和距离限制。
    'boundary.liubiao.zongshi': {
        'stage': 'PHASE_START_PREPARE', 'optional': False,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'ZONGSHI_PREPARE'}],
        'queries': [
            {'property': 'hand_limit', 'operation': 'ADD', 'value': 3},
            {'property': 'slash_limit', 'operation': 'SET',
             'when': {'op': 'MARK', 'args': [{'ref': 'owner'}, 'zongshi']}, 'value': None},
            {'property': 'slash_distance_unlimited',
             'when': {'op': 'MARK', 'args': [{'ref': 'owner'}, 'zongshi']}, 'value': True},
        ],
    },
    # 出牌阶段开始时，你可以选择一项：1.摸三张牌，本阶段不能使用【杀】；
    # 2.摸一张牌，本阶段造成伤害后摸一张牌；3.本阶段使用【杀】无距离限制，且可多使用一张【杀】。
    'boundary.caozhang.jiangchi': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'JIE_JIANGCHI'}],
        'queries': [
            {'property': 'slash_distance_unlimited',
             'when': {'op': 'EQ', 'args': [
                 {'op': 'MARK', 'args': [{'ref': 'owner'}, 'jiangchi']}, 3]},
             'value': True},
            {'property': 'slash_limit', 'operation': 'ADD',
             'when': {'op': 'EQ', 'args': [
                 {'op': 'MARK', 'args': [{'ref': 'owner'}, 'jiangchi']}, 3]},
             'value': 1},
        ],
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'world.phase_state.phase'}, 'PLAY']},
                 {'op': 'EQ', 'args': [
                     {'op': 'MARK', 'args': [{'ref': 'owner'}, 'jiangchi']}, 2]}]},
             'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}]},
        ],
    },
    # 出牌阶段限一次，你可以选择一名其他角色，令其获得另一名其他角色的一张牌。
    # 若其获得的牌不是来自装备区的牌，你摸一张牌。其获得牌后你可以让二者手牌较少的角色摸一张牌。
    'boundary.bulianshi.anxu': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'ANXU_RESOLVE'}],
    },
    # 当你死亡时，你可以令一名其他角色（杀死你的角色除外）摸三张牌并回复1点体力。
    'boundary.bulianshi.zhuiyi': {
        'listeners': [
            {'stage': 'DEATH_EFFECT', 'optional': True, 'persistent_rule': True,
             'continue_after_owner_death': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
             'choice_target': {'other': True},
             'effects': [{'op': 'ZHUIYI'}]},
        ],
    },
    # 当你成为其他角色使用【杀】或普通锦囊牌的目标后，你可以失去1点体力，令此牌对你无效。
    # 然后你弃置该角色一张牌。
    'boundary.wangyi.zhenlie': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'OR', 'args': [
                     {'op': 'USED_CARD_IS_SLASH'},
                     {'op': 'AND', 'args': [
                         {'op': 'EQ', 'args': [
                             {'ref': 'event.payload.card_view.category'}, '锦囊牌']},
                         {'op': 'NOT_IN', 'args': [
                             {'ref': 'event.payload.card_view.name'},
                             ['乐不思蜀', '兵粮寸断', '闪电']]}]}]}]},
             'effects': [{'op': 'ZHENLIE'}]},
        ],
    },
    # 结束阶段，你可以摸至多X张牌（X为你已损失体力值），然后你可以将等量的手牌交给其他角色。
    'boundary.wangyi.miji': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'MIJI'}],
    },
    # 出牌阶段结束时，若你的手牌数大于你的体力值，或当你受到1点伤害后，你可以摸一张牌，
    # 然后将一张手牌置于武将牌上称为“权”；你的手牌上限+X（X为“权”的数量）。
    'boundary.zhonghui.quanji': {
        'listeners': [
            {'stage': 'PHASE_END_PLAY', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [
                     {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]},
                     {'op': 'HP', 'args': [{'ref': 'owner'}]}]}]},
             'effects': [{'op': 'QUANJI'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [{'ref': 'event.payload.final_amount'}, 0]}]},
             'effects': [{'op': 'QUANJI'}]},
        ],
        'queries': [{'property': 'hand_limit', 'operation': 'ADD',
                     'value': {'op': 'QUAN_COUNT'}}],
    },
    # 觉醒技，准备阶段，若“权”的数量不小于3，你减1点体力上限，
    # 并选择一项：1.回复1点体力；2.摸两张牌。然后你获得技能“排异”。
    'boundary.zhonghui.zili': {
        'stage': 'PHASE_START_PREPARE', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'GE', 'args': [{'op': 'QUAN_COUNT'}, 3]}]},
        'effects': [{'op': 'ZILI', 'skill': 'boundary.界钟会.skill_3'}],
    },
    # 出牌阶段限一次，你可以移去一张“权”，令一名角色摸两张牌；
    # 若该角色的手牌多于你，则你对其造成1点伤害。
    'boundary.zhonghui.paiyi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'condition': {'op': 'GE', 'args': [{'op': 'QUAN_COUNT'}, 1]},
        'target': {'living': True},
        'effects': [{'op': 'PAIYI'}],
    },
    # 准备阶段，你可以摸一张牌并弃置一张牌。若如此做，你选择距离为1的一名角色，
    # 该角色本回合不能使用或打出与你弃置的牌同颜色的手牌。
    'boundary.madai.qianxi': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'QIANXI'}],
    },
    # 其他角色的结束阶段，若你本回合未成为过其使用牌的目标，你摸一张牌；
    # 否则你可以弃置X张牌对其造成1点伤害（X为你本回合成为其使用牌的目标次数）。
    'boundary.zhuran.danshou': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, None]}]},
             'effects': [{'op': 'DANSHOU_HIT'}]},
            {'stage': 'TURN_START', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'DANSHOU_RESET'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, None]}]},
             'effects': [{'op': 'DANSHOU_RESOLVE'}]},
        ],
    },
    # 结束阶段，你可以对本回合失去过牌的一名其他角色造成1点伤害。
    'boundary.liru.juece': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'JUECE_MARK'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'JUECE_RESOLVE'}]},
        ],
    },
    # 出牌阶段限一次，你可以展示一张黑色锦囊牌，将之置于牌堆顶，
    # 并令一名其他角色选择一项：1.交给你一张锦囊牌；2.弃置两张非锦囊牌（不足则只需弃1张）。
    'boundary.liru.miejie': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'MIEJIE'}],
    },
    # 限定技，出牌阶段，你可令所有其他角色依次选择一项：
    # 1.弃置大于上家弃置牌数的牌；2.受到2点火焰伤害。
    'boundary.liru.fencheng': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'effects': [{'op': 'FENCHENG'}],
    },
    # 若你的手牌数为全场最多，你可以跳过摸牌阶段；
    # 若你的体力值为全场最多，你可以跳过出牌阶段；
    # 若你的装备区里的牌数为全场最多且不为0，你可以跳过弃牌阶段。
    'boundary.zhuhuan.fenli': {
        'listeners': [
            {'stage': 'PHASE_START_DRAW', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GE', 'args': [
                     {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]},
                     {'op': 'MAX_HAND_COUNT'}]}]},
             'effects': [{'op': 'FENLI_SKIP'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GE', 'args': [
                     {'op': 'HP', 'args': [{'ref': 'owner'}]},
                     {'op': 'MAX_HP_ALL'}]}]},
             'effects': [{'op': 'FENLI_SKIP'}]},
            {'stage': 'PHASE_START_DISCARD', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [
                     {'op': 'EQUIPMENT_COUNT', 'args': [{'ref': 'owner'}]}, 0]},
                 {'op': 'GE', 'args': [
                     {'op': 'EQUIPMENT_COUNT', 'args': [{'ref': 'owner'}]},
                     {'op': 'MAX_EQUIPMENT_COUNT'}]}]},
             'effects': [{'op': 'FENLI_SKIP'}]},
        ],
    },
    # 回合结束后，你可以对至多X名其他角色各造成1点伤害（X为你本回合跳过的阶段数）。
    # 若如此做，你从牌堆中随机获得一张装备牌。
    'boundary.zhuhuan.pingkou': {
        'listeners': [
            {'stage': 'TURN_END', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'owner'},
                                           {'ref': 'world.turn_state.actor'}]},
             'effects': [{'op': 'PINGKOU_ARM'}]},
            {'stage': 'TURN_START', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'PINGKOU'}]},
        ],
    },
    # 其他角色的回合结束后，若其此回合内未对你造成过伤害，你可以选择一项：
    # 1.随机观看其两张手牌并获得其中一张；2.将其装备区里的一张牌置入你的装备区；3.摸一张牌。
    'boundary.caifuren.qieting': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
             'effects': [{'op': 'QIETING_MARK'}]},
            {'stage': 'TURN_END', 'optional': True, 'persistent_rule': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, None]}]},
             'effects': [{'op': 'QIETING_RESOLVE'}]},
        ],
    },
    # 限定技，出牌阶段，你可以将装备区里的所有牌交给一名其他角色，然后该角色选择一项：
    # 1.令你回复X点体力；2.对其攻击范围内的至多X名角色各造成1点伤害。
    'boundary.caifuren.xianzhou': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'target': {'other': True},
        'effects': [{'op': 'XIANZHOU'}],
    },
    # 你可以跳过出牌阶段：若如此做，本回合手牌上限等于体力上限；
    # 此回合结束后，你可以弃置一张手牌并令一名其他角色获得一个额外的回合。
    'boundary.liushan.fangquan': {
        'listeners': [
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'JIE_FANGQUAN_SKIP'}]},
            {'stage': 'TURN_END', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'owner'},
                                           {'ref': 'world.turn_state.actor'}]},
             'effects': [{'op': 'JIE_FANGQUAN_GRANT'}]},
        ],
    },
    # 出牌阶段限一次，你可以选择一名其他角色，然后除非该角色对你使用一张【杀】，
    # 否则你弃置其一张牌。
    'boundary.jiangwei.taoxin': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'TAOXIN'}],
    },
    # 觉醒技，准备阶段或结束阶段，若你没有手牌，你回复1点体力或摸两张牌，
    # 然后减1点体力上限，获得“观星”。
    'boundary.jiangwei.zhiji': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [
                     {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
             'effects': [{'op': 'ZHIJI', 'skill': 'boundary.界姜维.skill_3'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [
                     {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
             'effects': [{'op': 'ZHIJI', 'skill': 'boundary.界姜维.skill_3'}]},
        ],
    },
    # 觉醒技，准备阶段，若你的体力值不大于2，你减1点体力上限，然后获得“英姿”和“英魂”。
    'boundary.sunce.hunzi': {
        'stage': 'PHASE_START_PREPARE', 'optional': False,
        'limit': 1, 'limit_scope': 'MATCH',
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'GE', 'args': [2, {'op': 'HP', 'args': [{'ref': 'owner'}]}]}]},
        'effects': [{'op': 'AWAKEN_GRANT', 'max_hp': -1,
                     'skills': ['boundary.界孙策.skill_3', 'boundary.界孙策.skill_4']}],
    },
    # 当你于回合外失去牌后，你可以进行判定：若为红桃，则你获得此判定牌；
    # 否则你将生效后的判定牌置于你的武将牌上，称为“田”。你计算与其他角色的距离-X。
    'boundary.dengai.tuntian': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [{'ref': 'world.turn_state.actor'},
                                        {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [{'op': 'LOST_OWN_ZONE_COUNT',
                                        'args': [{'ref': 'owner'}]}, 0]}]},
             'effects': [{'op': 'TUNTIAN_JUDGE'}]},
        ],
        'queries': [{'property': 'distance', 'operation': 'ADD',
                     'value': {'op': 'TIAN_DISTANCE', 'args': [{'ref': 'owner'}]}}],
    },
    # 觉醒技，准备阶段，若“田”的数量不小于3，你减1点体力上限，然后获得“急袭”。
    'boundary.dengai.zaoxian': {
        'stage': 'PHASE_START_PREPARE', 'optional': False,
        'limit': 1, 'limit_scope': 'MATCH',
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'GE', 'args': [{'op': 'TIAN_COUNT', 'args': [{'ref': 'owner'}]}, 3]}]},
        'effects': [{'op': 'AWAKEN_GRANT', 'max_hp': -1,
                     'skills': ['boundary.界邓艾.skill_3']}],
    },
    # 你可以将一张“田”当【顺手牵羊】使用。
    'boundary.dengai.jixi': {
        'conversion': {'zones': ['SPECIAL_ZONE'], 'count': 1, 'outputs': ['顺手牵羊'],
                       'active_outputs': ['顺手牵羊'], 'category': '锦囊牌',
                       'attribute_policy': {'suit_policy': 'INHERIT_SINGLE',
                                            'rank_policy': 'UNRESOLVED',
                                            'color_policy': 'MATERIAL_COLOR_AGREEMENT'}},
    },
    # 游戏开始时，你随机获得三张武将牌作为化身牌，然后亮出其中一张，获得该化身牌的一个技能，
    # 且性别视为与该化身牌相同。回合开始时或结束后，你可以选择一项：
    # 1.更改亮出的化身牌；2.弃置至多两张未亮出的化身牌，然后获得等量的化身牌。
    'boundary.zuoci.huashen': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False, 'when': True,
             'effects': [{'op': 'HUASHEN_START', 'count': 3}]},
            {'stage': 'TURN_START', 'optional': True, 'persistent_rule': True,
             'when': {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'HUASHEN_TURN'}]},
            {'stage': 'TURN_END', 'optional': True, 'persistent_rule': True,
             'when': {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'HUASHEN_TURN'}]},
        ],
    },
    # 当你受到1点伤害后，若你拥有技能“化身”，你获得一张新的化身牌，并摸一张牌。
    'boundary.zuoci.xinsheng': {
        'stage': 'AFTER_DAMAGE', 'optional': False,
        'repeat': {'ref': 'event.payload.final_amount'},
        'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
        'effects': [{'op': 'XINSHENG', 'huashen_skill': 'boundary.界左慈.skill_1'}],
    },
    # 你可以将一张黑色基本牌或装备牌当【兵粮寸断】使用；
    # 你对手牌数大于等于你的角色使用【兵粮寸断】无距离限制。
    'boundary.xuhuang.duanliang': {
        'conversion': {'zones': ['HAND', 'EQUIPMENT'], 'count': 1, 'color': 'black',
                       'categories': ['基本牌', '武器', '防具', '坐骑（-1）', '坐骑（+1）',
                                      '宝物'],
                       'outputs': ['兵粮寸断'], 'active_outputs': ['兵粮寸断'],
                       'category': '锦囊牌',
                       'attribute_policy': {'suit_policy': 'INHERIT_SINGLE',
                                            'rank_policy': 'UNRESOLVED',
                                            'color_policy': 'MATERIAL_COLOR_AGREEMENT'}},
        'queries': [{'property': 'trick_distance_unlimited_against',
                     'value': {'op': 'RICHER_HAND_LIVING', 'args': [{'ref': 'owner'}]}}],
    },
    # 锁定技，一名其他角色跳过摸牌阶段后，你摸一张牌。
    'boundary.xuhuang.jiezi': {
        'listeners': [
            {'stage': 'PHASE_SKIP_REQUESTED', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.phase'}, 'DRAW']}]},
             'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}]},
        ],
    },
    # 锁定技，【南蛮入侵】对你无效；当其他角色使用的【南蛮入侵】结算结束后，你获得之。
    'boundary.zhurong.juxiang': {
        'queries': [{'property': 'card_effect_immune', 'value': ['南蛮入侵']}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False, 'persistent_rule': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.name'}, '南蛮入侵']},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]}]},
             'effects': [{'op': 'JUXIANG_GAIN'}]},
        ],
    },
    # 当你使用【杀】指定目标后，你可以与其拼点：
    # 若你赢，你获得其一张牌；若你没赢，你与其交换拼点的牌。
    'boundary.zhurong.lieren': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'USED_CARD_IS_SLASH'},
            {'op': 'GT', 'args': [{'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]},
            {'op': 'GT', 'args': [{'op': 'HAND_COUNT',
                                   'args': [{'ref': 'event.target'}]}, 0]}]},
        'effects': [{'op': 'LIEREN_CONTEST'}],
    },
    # 出牌阶段限一次，你可以选择一名其他角色，对其造成1点火焰伤害。
    'boundary.wolong.huoli': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'DAMAGE', 'source': {'ref': 'owner'},
                     'target': {'ref': 'args.target'}, 'amount': 1, 'nature': 'FIRE'}],
    },
    # 每轮开始时，你可以记录一个锦囊牌的牌名（每种牌名限一次）；
    # 本轮当其他角色使用与记录牌名相同的牌时，你令此牌无效，然后摸一张牌。
    'boundary.wolong.kanpo': {
        'listeners': [
            {'stage': 'TURN_START', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
                 {'op': 'KANPO_NEW_ROUND', 'args': [{'ref': 'owner'}]}]},
             'effects': [{'op': 'KANPO_RECORD'}]},
            {'stage': 'CARD_USE_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.category'},
                                       '锦囊牌']}]},
             'effects': [{'op': 'KANPO_NULLIFY'}]},
        ],
    },
    # 当你使用【杀】指定目标后，你可以弃置目标角色一张牌：
    # 若为装备牌，该角色不能使用【闪】；若不为装备牌，你获得此牌。
    'boundary.pangde.mengjin': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'USED_CARD_IS_SLASH'},
            {'op': 'GT', 'args': [{'op': 'OWN_CARD_COUNT', 'args': [
                {'ref': 'event.target'}]}, 0]}]},
        'effects': [{'op': 'MENGJIN'}],
    },
    # 锁定技，你计算与其他角色的距离-1。
    'boundary.pangde.mashu': {
        'queries': [{'property': 'distance', 'operation': 'ADD', 'value': -1}],
    },
    # 当你受到1点伤害后，你可以令一名角色摸两张牌；
    # 然后若其手牌数小于其体力上限，你摸一张牌。
    'boundary.xunyu.jieming': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'repeat': {'ref': 'event.payload.final_amount'},
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'GT', 'args': [{'ref': 'event.payload.final_amount'}, 0]}]},
        'effects': [{'op': 'JIEMING_JIE'}],
    },
    # 出牌阶段，你可以将两张花色相同的手牌当【万箭齐发】使用（每阶段每种花色限一次）；
    # 其他角色响应你使用的【万箭齐发】打出【闪】时，你与其各摸一张牌。
    'boundary.yuanshao.luanji': {
        'conversion': {'zones': ['HAND'], 'count': 2, 'suit_match': True,
                       'outputs': ['万箭齐发'], 'active_outputs': ['万箭齐发'],
                       'category': '锦囊牌'},
        'dynamic_conversion': {'kind': 'UNUSED_SUIT_THIS_PHASE'},
        'listeners': [
            {'stage': 'AFTER_RESPONSE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.name'}, '闪']}]},
             'effects': [{'op': 'LUANJI_RESPONSE'}]},
        ],
    },
    # 摸牌阶段，你可以改为展示牌堆顶两张牌并获得其中一张，此回合可以将与其中一张
    # 颜色不同的手牌当【决斗】使用；当你因以此法使用的【决斗】受到伤害后，
    # 你可以获得此次【决斗】中其他角色打出的【杀】。
    'boundary.yanliangwenchou.shuangxiong': {
        'stage': 'PHASE_START_DRAW', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'SHUANGXIONG_REPLACE', 'reveal': 2}],
        'conversion': {'zones': ['HAND'], 'count': 1, 'outputs': ['决斗'],
                       'active_outputs': ['决斗'], 'category': '锦囊牌',
                       'active_phase': True},
        'dynamic_conversion': {'kind': 'DIFFERENT_COLOR_FROM_RECORDED'},
        'listeners': [
            {'stage': 'AFTER_RESPONSE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.name'}, '杀']}]},
             'effects': [{'op': 'SHUANGXIONG_COLLECT'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
             'effects': [{'op': 'SHUANGXIONG_GAIN'}]},
        ],
    },
    # 限定技，出牌阶段，你可以失去任意点体力，然后直到回合结束，
    # 你计算与其他角色的距离-X，且你可以多使用X张【杀】（X为你失去的体力值）。
    'boundary.weiyan.qimou': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'when': {'op': 'GT', 'args': [{'op': 'HP', 'args': [{'ref': 'owner'}]}, 1]},
        'effects': [{'op': 'QIMOU'}],
        'queries': [
            {'property': 'distance', 'operation': 'ADD',
             'value': {'op': 'QIMOU_DISTANCE', 'args': [{'ref': 'owner'}]}},
            {'property': 'slash_limit', 'operation': 'ADD',
             'value': {'op': 'MARK', 'args': [{'ref': 'owner'}, 'qimou']}},
        ],
    },
}
