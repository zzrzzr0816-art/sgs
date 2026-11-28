"""万象·离 技能程序（结构化 Skill IR）。

每个程序只声明标准时机、条件、费用、目标、限制与效果；执行原语在
wanxiang_li_mechanisms。锁定技只用 optional=False 的 listeners/stage 或 queries。
"""

OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}
NAME = {'ref': 'event.payload.card_view.name'}
CATEGORY = {'ref': 'event.payload.card_view.category'}
SUIT = {'ref': 'event.payload.card_view.suit'}
SLASH = ['杀', '火杀', '雷杀']
BIFA = 'myriad.chenlin.bifa'
ZHENGJIAN = 'myriad.sufei.zhengjian'


def expr(op, *args):
    return {'op': op, 'args': list(args)}


def ref(path):
    return {'ref': path}


PROGRAMS = {
    # --- 关银屏 -----------------------------------------------------------
    # 雪恨：出牌阶段限一次，令至多X名角色进入连环状态，并对其中一名造成1点火焰伤害。
    'myriad.guanyinping.xuehen': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'condition': expr('LI_XUEHEN_READY', OWNER),
        'effects': [{'op': 'LI_XUEHEN'}],
    },
    # 虎啸：锁定技，你对一名角色造成火焰伤害后，你与其各摸一张，
    # 且本回合你对其使用牌无次数限制。
    'myriad.guanyinping.huxiao': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': expr('AND',
                          expr('EQ', SOURCE, OWNER),
                          expr('EQ', ref('event.payload.nature'), 'FIRE'),
                          expr('GT', ref('event.payload.final_amount'), 0),
                          expr('LIVING', TARGET),
                          expr('NE', TARGET, OWNER)),
             'effects': [{'op': 'LI_HUXIAO'}]}],
    },
    # 武继：觉醒技，结束阶段若本回合造成过3点或更多伤害，
    # 加1点体力上限并回复1点，然后获得[武圣]。
    'myriad.guanyinping.wuji': {
        'stage': 'PHASE_START_FINISH', 'optional': False,
        'limit': 1, 'limit_scope': 'MATCH',
        'when': expr('AND', expr('EQ', SOURCE, OWNER),
                     expr('LI_WUJI_READY', OWNER)),
        'effects': [{'op': 'LI_WUJI'}],
    },
    # 武圣（觉醒获得）：一张红色牌当【杀】使用或打出；方块【杀】无距离限制。
    'myriad.guanyinping.wusheng': {
        'conversion': {'zones': ['HAND', 'EQUIPMENT'], 'count': 1,
                       'color': 'red', 'outputs': ['杀']},
        'queries': [{'property': 'slash_distance_unlimited_suits',
                     'value': ['diamond']}],
    },

    # --- 孙鲁育 -----------------------------------------------------------
    # 魅步：其他角色出牌阶段开始时，若你在其攻击范围内，可弃一张牌，
    # 令其本回合视为拥有技能[止息]；其因止息弃置的牌你获得之。
    'myriad.sunluyu.meibu': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': expr('LI_MEIBU_READY', OWNER),
        'effects': [{'op': 'LI_MEIBU'}],
        'listeners': [
            {'stage': 'TURN_END', 'optional': False,
             'when': expr('LI_MEIBU_CLEANUP_READY', OWNER, 'myriad.sunluyu.meibu'),
             'effects': [{'op': 'LI_MEIBU_CLEANUP'}]}],
    },
    # 止息（临时获得）：锁定技，使用【杀】或锦囊牌时须弃一张手牌，否则此牌无效。
    'myriad.sunluyu.zhixi': {
        'stage': 'CARD_USING', 'optional': False,
        'when': expr('AND', expr('EQ', SOURCE, OWNER),
                     expr('OR', expr('IN', NAME, SLASH),
                          expr('EQ', CATEGORY, '锦囊牌'))),
        'effects': [{'op': 'LI_ZHIXI'}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': expr('LI_ZHIXI_NULLIFY_READY', OWNER),
             'effects': [{'op': 'LI_ZHIXI_NULLIFY'}]}],
    },
    # 穆穆：出牌阶段开始时，弃置场上一张装备牌令本阶段出杀次数+1，
    # 或获得场上一张装备牌。
    'myriad.sunluyu.mumu': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': expr('AND', expr('EQ', SOURCE, OWNER),
                     expr('LI_MUMU_READY', OWNER)),
        'effects': [{'op': 'LI_MUMU'}],
    },

    # --- 星周不疑 ---------------------------------------------------------
    # 慧夭：出牌阶段限一次，受到1点无来源伤害，然后摸一张且本回合手牌上限+1；
    # 若如此做，令一名其他角色视为对另一名角色造成过1点伤害。
    'myriad.xingzhoubuyi.huiyao': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'condition': expr('LI_HUIYAO_READY', OWNER),
        'effects': [{'op': 'LI_HUIYAO'}],
    },
    # 雀颂：一名角色的结束阶段，若你于此回合受到过伤害，
    # 可令一名角色选择摸三张并复原武将牌，或回复1点体力。
    'myriad.xingzhoubuyi.quesong': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('LI_QUESONG_READY', OWNER),
        'effects': [{'op': 'LI_QUESONG'}],
    },

    # --- 李典 -------------------------------------------------------------
    # 恂恂：摸牌阶段开始时观看牌堆顶四张，两张置于牌堆顶、其余置于牌堆底；
    # 结束阶段获得牌堆底的两张牌。
    'myriad.lidian.xunxun': {
        'stage': 'PHASE_START_DRAW', 'optional': True,
        'when': expr('AND', expr('EQ', SOURCE, OWNER),
                     expr('LI_XUNXUN_READY', OWNER)),
        'effects': [{'op': 'LI_XUNXUN'}],
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': False,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'LI_XUNXUN_BOTTOM'}]}],
    },
    # 忘隙：你对其他角色造成伤害，或受到其他角色造成的伤害后，可各摸一张。
    'myriad.lidian.wangxi': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': expr('LI_WANGXI_READY', OWNER),
             'effects': [{'op': 'LI_WANGXI'}]}],
    },

    # --- 潘濬 -------------------------------------------------------------
    # 观微：一名角色的出牌阶段结束时，若其本回合使用过大于1张牌且花色均相同，
    # 且你本回合未发动过，可弃一张牌，令其摸两张并获得一个额外出牌阶段。
    'myriad.panjun.guanwei': {
        'stage': 'PHASE_END_PLAY', 'optional': True,
        'limit': 1, 'limit_scope': 'TURN',
        'when': expr('LI_GUANWEI_READY', OWNER),
        'effects': [{'op': 'LI_GUANWEI'}],
    },
    # 公清：锁定技，受到伤害时，来源攻击范围小于3则只受1点，大于3则伤害+1。
    'myriad.panjun.gongqing': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': False,
             'when': expr('LI_GONGQING_READY', OWNER),
             'effects': [{'op': 'LI_GONGQING'}]}],
    },

    # --- 苏飞 -------------------------------------------------------------
    # 诤荐：锁定技，结束阶段选择一名角色；你下个回合开始时，
    # 该角色摸X张（X为其成为目标后使用或打出的牌数，至多体力上限且不大于5）。
    'myriad.sufei.zhengjian': {
        'stage': 'PHASE_START_FINISH', 'optional': False,
        'when': expr('EQ', SOURCE, OWNER),
        'effects': [{'op': 'LI_ZHENGJIAN'}],
        'listeners': [
            {'stage': 'TURN_START', 'optional': False,
             'when': expr('LI_ZHENGJIAN_RESOLVE_READY', OWNER, ZHENGJIAN),
             'effects': [{'op': 'LI_ZHENGJIAN_RESOLVE'}]}],
    },
    # 告援：成为【杀】的目标时，可弃一张牌，将此【杀】转移给有“诤荐”标记的角色。
    'myriad.sufei.gaoyuan': {
        'listeners': [
            {'stage': 'BECOME_TARGET_CONFIRMING', 'optional': True,
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('IN', NAME, SLASH),
                          expr('NE', SOURCE, OWNER),
                          expr('LI_GAOYUAN_READY', OWNER, ZHENGJIAN)),
             'effects': [{'op': 'LI_GAOYUAN'}]}],
    },

    # --- 董承 -------------------------------------------------------------
    # 承诏：一名角色的结束阶段，若你本回合获得过至少两张手牌，
    # 可与一名角色拼点；若你赢，视为你对其使用一张无视防具的【杀】。
    'myriad.dongcheng.chengzhao': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('LI_CHENGZHAO_READY', OWNER),
        'effects': [{'op': 'LI_CHENGZHAO'}],
    },

    # --- 陈琳 -------------------------------------------------------------
    # 笔伐：结束阶段将一张手牌扣置于没有“笔伐”牌的一名其他角色武将旁；
    # 该角色准备阶段观看并选择交同类手牌获得此牌，或移去并失去1点体力。
    'myriad.chenlin.bifa': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': expr('LI_BIFA_READY', OWNER, BIFA),
        'effects': [{'op': 'LI_BIFA'}],
        'listeners': [
            {'stage': 'PHASE_START_PREPARE', 'optional': False,
             'when': expr('LI_BIFA_PENDING', OWNER, BIFA),
             'effects': [{'op': 'LI_BIFA_RESOLVE'}]}],
    },
    # 颂词：出牌阶段，令手牌少于体力的角色摸两张，或令手牌多于体力的角色
    # 弃置两张；每名角色限一次。
    'myriad.chenlin.songci': {
        'active': True,
        'condition': expr('LI_SONGCI_READY', OWNER, 'myriad.chenlin.songci'),
        'effects': [{'op': 'LI_SONGCI'}],
    },

    # --- 陶谦 -------------------------------------------------------------
    # 招祸：锁定技，有角色进入濒死状态时，你的体力上限变为1，
    # 然后摸X张（X为以此法减少的体力上限数，至少1）。
    'myriad.taoqian.zhaohuo': {
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': False,
             'when': expr('LIVING', OWNER),
             'effects': [{'op': 'LI_ZHAOHUO'}]}],
    },
    # 义襄：每回合限一次，成为其他角色使用牌的目标后，若其体力不小于你，
    # 可随机获得牌堆里一张你没有的基本牌。
    'myriad.taoqian.yixiang': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'limit': 1, 'limit_scope': 'TURN',
             'when': expr('AND', expr('EQ', TARGET, OWNER),
                          expr('NE', SOURCE, OWNER),
                          expr('LIVING', SOURCE),
                          expr('GE', expr('HP', SOURCE), expr('HP', OWNER)),
                          expr('LI_YIXIANG_READY', OWNER)),
             'effects': [{'op': 'LI_YIXIANG'}]}],
    },
    # 揖让：出牌阶段开始时，可将所有非基本牌交给一名体力上限大于你的
    # 其他角色，调整体力上限至与其相同，并回复X点体力（X为交出的牌数）。
    'myriad.taoqian.yirang': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': expr('AND', expr('EQ', SOURCE, OWNER),
                     expr('LI_YIRANG_READY', OWNER)),
        'effects': [{'op': 'LI_YIRANG'}],
    },
}
