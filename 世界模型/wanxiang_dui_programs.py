"""万象·兑 技能程序（结构化 Skill IR）。"""

OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}
NAME = {'ref': 'event.payload.card_view.name'}
CATEGORY = {'ref': 'event.payload.card_view.category'}
SLASH = ['杀', '火杀', '雷杀']


def expr(op, *args):
    return {'op': op, 'args': list(args)}


def IN(value, names):
    return {'op': 'IN', 'args': [value, names]}


def EQ(left, right):
    return {'op': 'EQ', 'args': [left, right]}


def NE(left, right):
    return {'op': 'NE', 'args': [left, right]}


def GT(left, right):
    return {'op': 'GT', 'args': [left, right]}


def AND(*args):
    return {'op': 'AND', 'args': list(args)}


def OR(*args):
    return {'op': 'OR', 'args': list(args)}


HAND = lambda player: expr('HAND_COUNT', player)

PROGRAMS = {
    # 司马师 景略：出牌阶段限一次，场上没有“死士”牌时观看一名角色手牌并
    # 标记一张；该牌被持有者使用时无效，非因使用进入弃牌堆或持有者回合
    # 结束后仍在其区域内则展示并获得之。
    'myriad.simashi.jinglue': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'condition': AND(expr('JINGLUE_NONE', OWNER),
                         expr('LIVING_WITH_HAND')),
        'effects': [{'op': 'JINGLUE'}],
        'listeners': [
            {'stage': 'CARD_USING', 'optional': False,
             'when': expr('JINGLUE_USE', OWNER),
             'effects': [{'op': 'JINGLUE_NEGATE'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': expr('JINGLUE_DISCARD', OWNER),
             'effects': [{'op': 'JINGLUE_GAIN'}]},
            {'stage': 'TURN_END', 'optional': False,
             'when': expr('JINGLUE_TURN_END', OWNER),
             'effects': [{'op': 'JINGLUE_GAIN'}]},
        ]},

    # 司马师 败移：限定技，出牌阶段若场上存在已受伤角色，指定两名其他
    # 角色交换座次。
    'myriad.simashi.baiyi': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'condition': expr('ANY_WOUNDED_LIVING'),
        'target': {'count': 2, 'other': True},
        'effects': [{'op': 'SWAP_SEATS', 'players': {'ref': 'args.target'}}]},

    # 孙乾 谦雅：成为锦囊牌的目标后，可将任意张手牌交给一名其他角色。
    'myriad.sunqian.qianya': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': AND(EQ(TARGET, OWNER), EQ(CATEGORY, '锦囊牌'),
                    GT(HAND(OWNER), 0), expr('OTHER_LIVING', OWNER)),
        'effects': [{'op': 'QIANYA'}]},

    # 孙乾 说盟：出牌阶段结束时可与一名角色拼点；赢则视为对自己使用
    # 【无中生有】，没赢则视为该角色对你使用【过河拆桥】。
    'myriad.sunqian.shuomeng': {
        'stage': 'PHASE_END_PLAY', 'optional': True,
        'when': AND(EQ(SOURCE, OWNER), GT(HAND(OWNER), 0),
                    expr('OTHER_WITH_HAND', OWNER)),
        'effects': [{'op': 'SHUOMENG'}]},

    # 张恭 遣信：出牌阶段限一次，将至多两张手牌随机分配给等量其他角色；
    # 获得“信”的角色下个准备阶段选择令你摸两张牌或本回合手牌上限-2。
    'myriad.zhanggong.qianxin': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 2},
        'condition': AND(GT(HAND(OWNER), 0), expr('OTHER_LIVING', OWNER)),
        'effects': [{'op': 'QIANXIN'}],
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': False,
             'when': expr('QIANXIN_READY'),
             'effects': [{'op': 'QIANXIN_RESOLVE'}]}]},

    # 张恭 镇行：结束阶段或受到伤害后，观看牌堆顶三张，获得其中花色与
    # 其余牌均不相同的一张。
    'myriad.zhanggong.zhenxing': {
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': EQ(SOURCE, OWNER), 'effects': [{'op': 'ZHENXING'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': EQ(TARGET, OWNER), 'effects': [{'op': 'ZHENXING'}]}]},

    # 星魏延 孤厉：出牌阶段限一次，将所有手牌当无距离、无次数限制且
    # 无视防具的普通【杀】使用；结算后可将手牌摸至体力值，若未造成伤害
    # 则失去1点体力。
    'myriad.xingweiyan.guli': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'requires_hand': True,
        'condition': expr('GULI_READY', OWNER),
        'effects': [{'op': 'GULI_USE'}, {'op': 'GULI_AFTER'}]},

    # 星魏延 骜肆：锁定技，出牌阶段对攻击范围内角色造成伤害后，本阶段
    # 对其使用牌不受次数限制；本回合首次造成伤害时回复1点体力。
    'myriad.xingweiyan.aosi': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': AND(EQ(SOURCE, OWNER), NE(TARGET, OWNER)),
             'effects': [{'op': 'AOSI'}]}]},

    # 曹纯 缮甲：出牌阶段开始时摸三张并弃置三张（本局每失去过一张装备区
    # 的牌少弃一张），可视为使用无距离且不计次数的【杀】；本次未弃置
    # 非装备牌则此【杀】伤害+1。
    'myriad.caochun.shanjia': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': EQ(SOURCE, OWNER),
        'effects': [{'op': 'SHANJIA'}]},

    # 杨阜 借兵：锁定技，受到伤害后须选择除来源外一名其他角色，获得其
    # 区域内一张牌并展示，若为装备牌则使用之。
    'myriad.yangfu.jiebing': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': EQ(TARGET, OWNER),
             'effects': [{'op': 'JIEBING'}]}]},

    # 杨阜 扞难：出牌阶段限一次，与一名其他角色拼点，拼点赢的角色对没
    # 赢的角色造成1点伤害。
    'myriad.yangfu.hannan': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True, 'requires_hand': True},
        'condition': expr('HANNAN_READY', OWNER),
        'effects': [{'op': 'HANNAN'}]},

    # 步骘 弘德：一次性获得或失去至少两张牌时，可令一名其他角色摸一张。
    'myriad.buzhi.hongde': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': expr('HONGDE_READY', OWNER),
             'effects': [{'op': 'HONGDE'}]}]},

    # 步骘 定叛：出牌阶段限两次，选择一名装备区有牌的角色令其摸一张，
    # 然后你选择弃置其一张装备牌，或其收回装备区里的牌且你对其造成1点伤害。
    'myriad.buzhi.dingpan': {
        'active': True, 'limit': 2, 'limit_scope': 'PHASE',
        'target': {'other': False, 'requires_cards': True,
                   'card_zones': ['EQUIPMENT']},
        'effects': [{'op': 'DINGPAN'}]},

    # 赵襄 芳魂：使用【杀】指定目标后或成为【杀】的目标后获得一个“梅影”。
    'myriad.zhaoxiang.fanghun': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': AND(OR(EQ(SOURCE, OWNER), EQ(TARGET, OWNER)),
                         IN(NAME, SLASH)),
             'effects': [{'op': 'FANGHUN_MARK'}]}]},

    # 赵襄 扶汉：限定技，回合开始时移去所有“梅影”并摸等量牌（至多5），
    # 若体力值最低则回复1点体力。
    'myriad.zhaoxiang.fuhan': {
        'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'stage': 'TURN_START', 'optional': True,
        'when': EQ(SOURCE, OWNER),
        'effects': [{'op': 'FUHAN'}]},
}
