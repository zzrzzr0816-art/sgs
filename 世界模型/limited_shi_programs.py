"""限定·始 系列技能程序。新增技能只在这里追加，不改共享内核。"""

PROGRAMS = {
    # 出牌阶段限一次，弃置两张颜色相同的手牌，选择一名其他角色：
    # 该角色摸两张牌，然后你摸三张牌。
    'limited.chenzhen.xemeng': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 2, 'max': 2, 'same_color': True},
        'target': {'other': True},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [
            {'op': 'DRAW', 'player': {'ref': 'args.target'}, 'count': 2},
            {'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 3},
        ],
    },
    # 限定/始/刘巴 锻币: 限定技，所有角色手牌总数大于角色数两倍时，
    # 令所有其他角色弃置至多3张（各为其手牌数一半向下取整），
    # 然后令一名角色获得其中随机三张。
    'limited.liuba.duanbi': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'condition': {'op': 'GT', 'args': [
            {'op': 'ADD', 'args': [
                {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]},
                {'op': 'OTHER_HAND_TOTAL', 'args': [{'ref': 'owner'}]}]},
            {'op': 'MUL', 'args': [2, {'op': 'LIVING_COUNT'}]}]},
        'effects': [{'op': 'DUANBI'}],
    },
    # 统度: 每回合限一次，成为其他角色使用牌的唯一目标时，令一名角色重铸一张牌。
    'limited.liuba.tongdu': {
        'stage': 'TARGET_CONFIRMED', 'optional': True, 'limit': 1, 'limit_scope': 'TURN',
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'SINGLE_TARGET_USE', 'args': [{'ref': 'event.payload.use_id'}]}]},
        'effects': [{'op': 'TONGDU'}],
    },
    # 限定/始/卞夫人 挽危: 出牌阶段限一次，弃置至多3张手牌，令一名其他角色摸等量牌；
    # 若弃置牌类型均不同，其回复1点体力。
    'limited.bianfuren.wanwei': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 3},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'target': {'other': True},
        'effects': [
            {'op': 'DRAW', 'player': {'ref': 'args.target'},
             'count': {'op': 'SELECTED_COUNT'}},
            {'op': 'IF', 'condition': {'op': 'SELECTED_CATEGORIES_DISTINCT'},
             'then': [{'op': 'RECOVER', 'target': {'ref': 'args.target'}, 'amount': 1}]},
        ],
    },
    # 约俭: 结束阶段，若手牌数小于当前体力值，补至当前体力值。
    'limited.bianfuren.yuejian': {
        'stage': 'PHASE_START_FINISH', 'optional': False,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'YUEJIAN'}],
    },
    # 限定/始/吴景 合击: 红色杀或决斗仅指定唯一其他目标时，结算结束后可对同目标
    # 使用一张杀或决斗；非转化牌使用时随机获得一张红色牌。
    'limited.wujing.heji': {
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '决斗']]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.color'}, 'red']},
                 {'op': 'HEJI_SINGLE_TARGET', 'args': [{'ref': 'event.payload.targets'}]}]},
             'effects': [{'op': 'HEJI'}]}],
    },
    # 流兵: 锁定技，出牌阶段使用的第一张非虚拟杀花色视为方块；
    # 其他角色出牌阶段的非转化黑色杀未造成伤害时，拥有者获得之。
    'limited.wujing.liubing': {
        'listeners': [
            {'stage': 'CARD_USE_DECLARE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'world.turn_state.actor'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'world.phase_state.phase'}, 'PLAY']},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'IS_PHYSICAL_USE', 'args': [{'ref': 'event.card'}]}]},
             'effects': [{'op': 'LIUBING_SUIT'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'world.turn_state.actor'},
                                       {'ref': 'event.source'}]},
                 {'op': 'EQ', 'args': [{'ref': 'world.phase_state.phase'}, 'PLAY']},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.color'}, 'black']},
                 {'op': 'IS_PHYSICAL_USE', 'args': [{'ref': 'event.card'}]}]},
             'effects': [{'op': 'LIUBING_GAIN'}]}],
    },
    # 限定/始/孙翊 躁厉: 锁定技，出牌阶段只能使用或打出本回合获得的手牌；
    # 使用或打出手牌时获得“厉”（至多4）；回合开始时移去所有厉并弃牌摸牌。
    'limited.sunyi.zaoli': {
        'queries': [{'property': 'use_requires_turn_gained', 'value': True}],
        'listeners': [
            {'stage': stage, 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'ALL_SUBCARDS_IN_HAND', 'args': [
                     {'ref': 'event.payload.subcards'}, {'ref': 'owner'}]}]},
             'effects': [{'op': 'ZAOLI_MARK'}]}
            for stage in ('CARD_USE_DECLARE', 'PLAY_DECLARE')]
        + [{'stage': 'TURN_START', 'optional': False,
            'when': {'op': 'AND', 'args': [
                {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                {'op': 'GE', 'args': [{'op': 'MARK_COUNT', 'args': [
                    {'ref': 'owner'}, '厉']}, 1]}]},
            'effects': [{'op': 'ZAOLI_TURN'}]}],
    },
    # 限定/始/崔琰 雅俊: 摸牌阶段多摸一张；出牌阶段开始时可用本回合获得的牌拼点。
    'limited.cuiyan.yajun': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'YAJUN_CONTEST'}],
        'listeners': [
            {'stage': 'DRAW_MODIFY', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.reason'}, 'phase_draw']}]},
             'effects': [{'op': 'EVENT_ADD', 'field': 'count', 'value': 1}]}],
    },
    # 尊嫡: 出牌阶段限一次，弃一张手牌并选择一名角色，判定：
    # 黑色其摸三张；红色其可以移动场上一张牌。
    'limited.cuiyan.zundi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'target': {'living': True, 'other': False},
        'effects': [{'op': 'ZUNDI'}],
    },
    # 限定/始/张昌蒲 抵诽: 锁定技，每回合限一次，受伤后摸一张并弃0-2张手牌，
    # 展示手牌；伤害牌无花色或无同花色手牌则回复1点体力。
    'limited.zhangchangpu.difei': {
        'stage': 'AFTER_DAMAGE', 'optional': False, 'limit': 1, 'limit_scope': 'TURN',
        'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
        'effects': [{'op': 'DIFEI'}],
    },
    # 严教: 出牌阶段限一次，将某种花色的所有手牌交给一名其他角色，
    # 对其造成1点伤害；下回合开始时摸等量牌。
    'limited.zhangchangpu.yanjiao': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'YANJIAO'}],
        'listeners': [
            {'stage': 'TURN_START', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'YANJIAO_TURN'}]}],
    },
    # 限定/始/杜预 武库: 锁定技，一名角色使用装备时获得一个武库标记（至多3）。
    'limited.duyu.wuku': {
        'listeners': [
            {'stage': 'CARD_USE_DECLARE', 'optional': False,
             'when': {'op': 'IN', 'args': [
                 {'ref': 'event.payload.card_view.category'},
                 ['武器', '防具', '坐骑（-1）', '坐骑（+1）']]},
             'effects': [{'op': 'WUKU_MARK'}]}],
    },
    # 三陈: 觉醒技，结束阶段若有3个武库，加1点体力上限并回复1点体力，
    # 然后获得灭吴。
    'limited.duyu.sanchen': {
        'stage': 'PHASE_START_FINISH', 'optional': False, 'limit': 1, 'limit_scope': 'MATCH',
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'EQ', 'args': [{'op': 'MARK_COUNT', 'args': [
                {'ref': 'owner'}, '武库']}, 3]}]},
        'effects': [{'op': 'SANCHEN', 'skill': 'limited.杜预.skill_3'}],
    },
    # 灭吴: 每回合限一次，弃1个武库标记，将一张牌当任意基本牌/锦囊牌使用，
    # 若如此做摸一张牌。
    'limited.duyu.miewu': {
        'active': True, 'limit': 1, 'limit_scope': 'TURN',
        'effects': [{'op': 'MIEWU'}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.payload.card_view.source_skill'}, {'ref': 'skill_id'}]},
             'effects': [{'op': 'MIEWU_FLUSH'}]}],
    },
    # 限定/始/糜夫人 闺秀: 锁定技，结束阶段体力为奇数摸一张，偶数回复1点。
    'limited.mifuren.guixiu': {
        'stage': 'PHASE_START_FINISH', 'optional': False,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'IF', 'condition': {'op': 'HP_ODD', 'args': [{'ref': 'owner'}]},
                     'then': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}],
                     'else': [{'op': 'RECOVER', 'target': {'ref': 'owner'}, 'amount': 1}]}],
    },
    # 清玉: 锁定技，受到伤害时弃两张牌并防止之。
    'limited.mifuren.qingyu': {
        'stage': 'DAMAGE_RECEIVING', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'GE', 'args': [{'op': 'OWN_CARD_COUNT', 'args': [{'ref': 'owner'}]}, 2]}]},
        'effects': [{'op': 'QINGYU'}],
    },
    # 悬存: 其他角色回合结束后，若体力值大于手牌数，可令其摸差值张牌。
    'limited.mifuren.xuancun': {
        'stage': 'TURN_END', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
            {'op': 'GT', 'args': [{'op': 'HP', 'args': [{'ref': 'owner'}]},
                                  {'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}]}]},
        'effects': [{'op': 'DRAW', 'player': {'ref': 'event.source'},
                     'count': {'op': 'HP_MINUS_HAND', 'args': [{'ref': 'owner'}]}}],
    },
    # 限定/始/王粲 七哀: 出牌阶段，令一名角色观看牌堆顶或拥有者随机两张手牌并选一张获得；
    # 若本回合选过同类型牌，其回复1点并摸一张，本回合技能失效。
    'limited.wangcan.qiai': {
        'active': True,
        'effects': [{'op': 'QIAI'}],
    },
    # 善檄: 出牌阶段开始时，可令一名其他角色获得或失去“檄”；
    # 拥有檄者回复体力后弃两张牌，否则流失1点体力。
    'limited.wangcan.shanxi': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'SHANXI'}],
        'listeners': [
            {'stage': 'AFTER_RECOVER', 'optional': False,
             'when': {'op': 'GT', 'args': [
                 {'op': 'MARK_COUNT', 'args': [{'ref': 'event.target'}, '檄']}, 0]},
             'effects': [{'op': 'SHANXI_RECOVER'}]}],
    },
    # 限定/始/孔融 礼让: 其他角色摸牌阶段开始时可令其多摸两张（无谦则获得谦）；
    # 有谦时其弃牌阶段结束可获得其弃置的至多两张牌；
    # 有谦时跳过下一个摸牌阶段并移除谦。
    'limited.kongrong.lirang': {
        'listeners': [
            {'stage': 'PHASE_START_DRAW', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'world.turn_state.actor'}]},
                 {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
                 {'op': 'EQ', 'args': [{'op': 'MARK_COUNT', 'args': [
                     {'ref': 'owner'}, '谦']}, 0]}]},
             'effects': [{'op': 'LIRANG_GRANT'}]},
            {'stage': 'PHASE_END_DISCARD', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
                 {'op': 'GE', 'args': [{'op': 'MARK_COUNT', 'args': [
                     {'ref': 'owner'}, '谦']}, 1]}]},
             'effects': [{'op': 'LIRANG_TAKE'}]},
            {'stage': 'TURN_START', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GE', 'args': [{'op': 'MARK_COUNT', 'args': [
                     {'ref': 'owner'}, '谦']}, 1]}]},
             'effects': [{'op': 'LIRANG_SKIP'}]}],
    },
    # 名仕: 锁定技，受到伤害后若有谦，伤害来源弃一张区域内牌；
    # 黑色拥有者获得之，红色拥有者回复1点体力。
    'limited.kongrong.mingshi': {
        'stage': 'AFTER_DAMAGE', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'GE', 'args': [{'op': 'MARK_COUNT', 'args': [
                {'ref': 'owner'}, '谦']}, 1]}]},
        'effects': [{'op': 'MINGSHI'}],
    },
    # 限定/始/周处 乡害: 锁定技，其他角色手牌上限-1；手牌区装备牌只能当酒使用。
    'limited.zhouqu.xianghai': {
        'queries': [{'property': 'other_hand_limit_modifier', 'value': -1}],
        'conversion': {'zones': ['HAND'], 'count': 1,
                       'categories': ['武器', '防具', '坐骑（-1）', '坐骑（+1）'],
                       'outputs': ['酒']},
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'when': {'op': 'LIVING', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'XIANGHAI_SETUP'}]}],
    },
    # 除害: 使命技，出牌阶段限一次，摸一张并与一名其他角色拼点（点数+4-装备数）；
    # 赢则观看其手牌并获得其拥有的类型牌各一张；装备区达到3张时使命成功。
    'limited.zhouqu.chuhai': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'CHUHAI'}],
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'CHUHAI_ACTIVE', 'args': [{'ref': 'owner'}]},
                 {'op': 'GE', 'args': [{'op': 'EQUIPMENT_COUNT', 'args': [
                     {'ref': 'owner'}]}, 3]}]},
             'effects': [{'op': 'CHUHAI_SUCCESS',
                          'skill': 'limited.周处.skill_3',
                          'lose': 'limited.周处.skill_1'}]}],
    },
    # 彰名: 锁定技，使用梅花牌不能被响应；每回合限一次，伤害其他角色后其随机弃一张手牌，
    # 拥有者获得其他类型牌各一张，这些牌不计入本回合手牌上限。
    'limited.zhouqu.zhangming': {
        'blocked_opponent_responses': {
            'use_names': ['杀', '火杀', '雷杀', '桃', '酒', '闪', '决斗', '过河拆桥',
                          '顺手牵羊', '无中生有', '借刀杀人', '桃园结义', '五谷丰登',
                          '万箭齐发', '南蛮入侵', '火攻', '铁索连环', '无懈可击',
                          '乐不思蜀', '兵粮寸断', '闪电'],
            'operation': 'ANY', 'use_suit': 'club',
            'names': ['闪', '杀', '火杀', '雷杀', '无懈可击']},
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False, 'limit': 1, 'limit_scope': 'TURN',
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'LIVING', 'args': [{'ref': 'event.target'}]}]},
             'effects': [{'op': 'ZHANGMING_HIT'}]}],
    },
    # 限定/始/蒋钦 俭衣: 锁定技，其他角色回合结束后，若本回合有防具牌被弃置且仍在弃牌堆，
    # 获得其中一张。
    'limited.jiangqin.jianyi': {
        'stage': 'TURN_END', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'LIVING', 'args': [{'ref': 'owner'}]}]},
        'effects': [{'op': 'JIANYI'}],
    },
    # 尚义: 出牌阶段限一次，弃一张牌并选择一名有手牌的其他角色，
    # 其查看你的手牌，然后你查看其手牌并获得其中一张。
    'limited.jiangqin.shangyi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'target': {'other': True},
        'effects': [{'op': 'SHANGYI'}],
    },
    # 限定/始/蔡贞姬 舍裔: 每轮限一次，其他角色受到伤害时，若其体力不大于你，
    # 可将X张牌交给该角色（X为你的体力值）并防止此伤害。
    'limited.caizhenji.sheyi': {
        'stage': 'DAMAGE_RECEIVING', 'optional': True, 'limit': 1, 'limit_scope': 'ROUND',
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'LIVING', 'args': [{'ref': 'event.target'}]},
            {'op': 'GE', 'args': [{'op': 'HP', 'args': [{'ref': 'owner'}]},
                                  {'op': 'HP', 'args': [{'ref': 'event.target'}]}]},
            {'op': 'GE', 'args': [{'op': 'OWN_CARD_COUNT', 'args': [{'ref': 'owner'}]},
                                  {'op': 'HP', 'args': [{'ref': 'owner'}]}]}]},
        'effects': [{'op': 'SHEYI'}],
    },
    # 天音: 结束阶段，获得本回合未使用过的类型牌各一张；
    # 若未获得牌，可以弃置一名其他角色的一张牌。
    'limited.caizhenji.tianyin': {
        'stage': 'PHASE_START_FINISH', 'optional': False,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'TIANYIN'}],
    },
    # 限定/始/羊祜 明伐: 结束阶段可明置一张手牌；下个出牌阶段开始时可与其拼点
    # （点数+2）；赢则获得其一张牌并随机获得点数少1的牌，没赢则本回合不能指定其他角色。
    'limited.yanghu.mingfa': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'GE', 'args': [{'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 1]}]},
        'effects': [{'op': 'MINGFA_REVEAL'}],
        'listeners': [
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'MINGFA_READY', 'args': [{'ref': 'owner'}]}]},
             'effects': [{'op': 'MINGFA_CONTEST'}]}],
    },
    # 戎备: 限定技，出牌阶段，令一名角色随机获得并使用其空装备栏对应类型的装备牌。
    'limited.yanghu.rongbei': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'effects': [{'op': 'RONGBEI'}],
    },
    # 限定/始/袁涣 请决: 每轮限一次，其他角色使用牌指定唯一目标（其体力小于使用者且未濒死）时，
    # 可摸一张与其拼点；赢则此牌无效，没赢则目标改为拥有者。
    'limited.yuanhuan.qingjue': {
        'stage': 'TARGET_CONFIRMED', 'optional': True, 'limit': 1, 'limit_scope': 'ROUND',
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'LIVING', 'args': [{'ref': 'event.target'}]},
            {'op': 'SINGLE_TARGET_USE', 'args': [{'ref': 'event.payload.use_id'}]},
            {'op': 'GT', 'args': [{'op': 'HP', 'args': [{'ref': 'event.source'}]},
                                  {'op': 'HP', 'args': [{'ref': 'event.target'}]}]},
            {'op': 'TARGET_HAS_HAND', 'args': [{'ref': 'event.source'}]}]},
        'effects': [{'op': 'QINGJUE'}],
    },
    # 奉节: 准备阶段可指定一名其他角色；其结束阶段你摸至4张或弃至其体力值；
    # 直到你的下回合开始。
    'limited.yuanhuan.fengjie': {
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'FENGJIE_CHOOSE'}]},
            {'stage': 'TURN_START', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'FENGJIE_CLEAR'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'when': {'op': 'FENGJIE_ACTIVE', 'args': [{'ref': 'event.source'},
                                                       {'ref': 'owner'}]},
             'effects': [{'op': 'FENGJIE_ACT'}]}],
    },
    # 限定/始/陈武董袭 毅烈: 出牌阶段开始时选择额外杀/杀被闪抵消摸牌，或背水兼得。
    'limited.chenwudongxi.yilie': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'YILIE'}],
        'listeners': [
            {'stage': 'SLASH_DODGED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'YILIE_DODGE_READY', 'args': [{'ref': 'owner'}]}]},
             'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}]}],
    },
    # 奋命: 出牌阶段限一次，令体力不大于你的其他角色横置；
    # 若其已横置则改为获得其一张牌。
    'limited.chenwudongxi.fenming': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'FENMING'}],
    },
    # 限定/始/骆统 勤政: 锁定技，累计使用或打出第3/5/8的倍数张牌时获得对应名称的牌。
    'limited.luotong.qinzheng': {
        'listeners': [
            {'stage': stage, 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'QINZHENG'}]}
            for stage in ('CARD_USE_DECLARE', 'PLAY_DECLARE')],
    },
    # 限定/始/高览 峻攻: 出牌阶段，弃X+1张牌或流失X+1点体力，
    # 视为使用无次数距离限制的杀；造成伤害则本回合失效。
    'limited.gaolan.jungong': {
        'active': True,
        'effects': [{'op': 'JUNGONG'}],
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'JUNGONG_HIT'}]}],
    },
    # 等力: 使用杀指定其他角色或成为其他角色杀的目标时，若体力相等可摸一张。
    'limited.gaolan.dengli': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                  ['杀', '火杀', '雷杀']]},
            {'op': 'EQ', 'args': [{'op': 'HP', 'args': [{'ref': 'event.source'}]},
                                  {'op': 'HP', 'args': [{'ref': 'event.target'}]}]},
            {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'event.target'}]},
            {'op': 'OR', 'args': [
                {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]}]}]},
        'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}],
    },
}
