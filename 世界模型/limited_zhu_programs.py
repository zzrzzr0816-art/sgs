OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}
NAME = {'ref': 'event.payload.card_view.name'}
CATEGORY = {'ref': 'event.payload.card_view.category'}
SLASH = ['杀', '火杀', '雷杀']
DELAYED_TRICKS = ['乐不思蜀', '兵粮寸断', '闪电']
MARK = '音'

PROGRAMS = {
    # 限定/竹/刘伶 酒颂: 可将一张锦囊牌当【酒】使用；任意角色使用【酒】时获得“醉”标记。
    'limited.liuling.jiusong': {
        'conversion': {'zones': ['HAND'], 'count': 1, 'categories': ['锦囊牌'],
                       'outputs': ['酒'], 'category': '基本牌'},
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [NAME, '酒']},
             'effects': [{'op': 'JIUSONG_MARK'}]}],
    },
    # 酕醄: 其他角色使用基本牌或非延时锦囊牌指定唯一目标时，可弃一个“醉”标记，
    # 令此牌改为随机指定一个目标；未成功改变则随机获得一张锦囊牌（每回合限一张）。
    'limited.liuling.maotao': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [SOURCE, OWNER]},
            {'op': 'LIVING', 'args': [SOURCE]},
            {'op': 'MAOTAO_READY', 'args': []},
            {'op': 'GT', 'args': [{'op': 'CHAR_MARK', 'args': [OWNER, '醉']}, 0]}]},
        'effects': [{'op': 'MAOTAO'}],
    },
    # 避仕: 锁定技，不能成为伤害类锦囊牌的目标。
    'limited.liuling.bishi': {
        'queries': [{'property': 'prohibited_names',
                     'value': ['决斗', '火攻', '万箭齐发', '南蛮入侵']}],
    },

    # 限定/竹/向秀 妙析: 出牌阶段限一次，与一名其他角色各展示一张手牌并按颜色/类型/点数结算。
    'limited.xiangxiu.miaoxi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'MIAOXI'}],
    },
    # 思旧: 你的回合结束时，若本回合获得过其他角色的牌，可摸一张牌并观看一名其他角色的手牌。
    'limited.xiangxiu.sijiu': {
        'stage': 'TURN_END', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'GAINED_OTHER_CARDS', 'args': [OWNER]}]},
        'effects': [{'op': 'SIJIU'}],
    },

    # 限定/竹/山涛 节身: 回合开始时，可执行一个额外弃牌阶段，摸两张牌，
    # 令一名角色跳过下个弃牌阶段。
    'limited.shantao.jieshen': {
        'stage': 'TURN_START', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'JIESHEN_EXTRA'}],
        'listeners': [
            {'stage': 'PHASE_START_DISCARD', 'optional': False,
             'when': {'op': 'JIESHEN_SKIP_READY', 'args': [OWNER]},
             'effects': [{'op': 'JIESHEN_SKIP'}]}],
    },
    # 启事: 手牌首次于回合内因弃置进入弃牌堆时，回复1点体力；
    # 若弃置牌不为装备牌，可视为使用一张同类型牌。
    'limited.shantao.qishi': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'QISHI_FIRST', 'args': [OWNER]},
             'effects': [{'op': 'QISHI'}]}],
    },

    # 限定/竹/嵇康 激慨: 锁定技，你的回合外其他角色不能响应你使用的牌；
    # 你的回合内你不能响应其他角色使用的牌。
    'limited.jikang.jikai': {
        'blocked_opponent_responses': {
            'all_responses': True,
            'owner_when': {'op': 'NE', 'args': [
                {'ref': 'world.turn_state.actor'}, OWNER]}},
        'self_response_blocked': {'own_turn_only': True},
    },
    # 清狂: 出牌阶段，可弃一张牌（每种颜色限一次）并摸两张牌；
    # 结束阶段弃置本回合以此法获得的所有手牌。
    'limited.jikang.qingkuang': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'QINGKUANG'}],
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'QINGKUANG_END'}]}],
    },
    # 音忆: 失去牌时获得“音”标记（上限5）；一名角色的结束阶段可弃三个标记，
    # 选择弃一张牌视为对其使用杀，或摸一张牌。
    'limited.jikang.yinyi': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'YINYI_LOSS', 'args': [OWNER]},
             'effects': [{'op': 'YINYI_MARK'}]},
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'GT', 'args': [{'op': 'CHAR_MARK', 'args': [OWNER, MARK]}, 2]}]},
             'effects': [{'op': 'YINYI'}]}],
    },

    # 限定/竹/王戎 俭吝: 任意角色回合结束后，若本回合你有基本牌因使用或打出
    # 进入弃牌堆，可获得其中一张。
    'limited.wangrong.jianlin': {
        'stage': 'TURN_END', 'optional': True,
        'when': {'op': 'JIANLIN_AVAILABLE', 'args': [OWNER]},
        'effects': [{'op': 'JIANLIN'}],
    },
    # 死孝: 游戏开始时选择一名其他角色；每回合限一次，该角色出牌阶段开始时
    # 可观看并使用你的一张牌，然后你摸一张牌。
    'limited.wangrong.sixiao': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': False,
             'when': {'op': 'LIVING', 'args': [OWNER]},
             'effects': [{'op': 'SIXIAO_CHOOSE'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True, 'limit': 1, 'limit_scope': 'TURN',
             'choice_player': {'ref': 'event.source'},
             'when': {'op': 'AND', 'args': [
                 {'op': 'SIXIAO_TARGET', 'args': [OWNER, 'limited.wangrong.sixiao',
                                                  {'ref': 'event.source'}]},
                 {'op': 'LIVING', 'args': [SOURCE]}]},
             'effects': [{'op': 'SIXIAO_USE'}]}],
    },

    # 限定/竹/阮籍 咏怀: 出牌阶段限一次，弃一张牌并按类型执行对应分支。
    'limited.ruanji.yonghuai': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'YONGHUAI'}],
        'queries': [{'property': 'hand_limit_exempt_categories',
                     'value': {'op': 'YONGHUAI_EXEMPT', 'args': [OWNER]}}],
    },
    # 穷途: 进入濒死状态时，若咏怀剩余分支大于1，可移除一个分支，回复1点体力，
    # 令一名其他角色执行该分支的效果。
    'limited.ruanji.qiongtu': {
        'stage': 'DYING_ENTER', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [TARGET, OWNER]},
            {'op': 'GT', 'args': [{'op': 'YONGHUAI_BRANCHES', 'args': [OWNER]}, 1]}]},
        'effects': [{'op': 'QIONGTU'}],
    },
}
