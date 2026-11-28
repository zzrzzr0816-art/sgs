"""万象·巽 技能程序（结构化 Skill IR）。

每个程序只声明标准时机、条件、费用、目标与效果；执行原语在
wanxiang_xun_mechanisms。被动/锁定技只用 listeners 或 queries。
"""

OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}
NAME = {'ref': 'event.payload.card_view.name'}
SLASH = ['杀', '火杀', '雷杀']
DAMAGE_TRICKS = ['决斗', '南蛮入侵', '万箭齐发', '火攻']


def expr(op, *args):
    return {'op': op, 'args': list(args)}


def ref(path):
    return {'ref': path}


# --- 孙寒华 ---------------------------------------------------------------
# 冲虚：准备阶段至多选两项（升级妙剑/升级莲华/摸两张）；仅选一项额外摸两张。
CHONGXU = {
    'stage': 'PHASE_START_PREPARE',
    'optional': True,
    'when': expr('EQ', SOURCE, OWNER),
    'effects': [{'op': 'XUN_CHONGXU'}],
}

# 妙剑：出牌阶段限一次，按当前等级转化【刺杀】（合法简化为【杀】）或【无中生有】。
MIAOJIAN = {
    'active': True,
    'limit': 1,
    'limit_scope': 'PHASE',
    'xun_active': 'miaojian',
    'cards': {'zones': ['HAND'], 'min': 0, 'max': 1},
    'target': {'min': 0, 'max': 1},
    'effects': [{'op': 'XUN_MIAOJIAN'}],
    'listeners': [
        {'stage': 'AFTER_RESPONSE', 'optional': False,
         'when': expr('XUN_ASSASSINATE_READY', OWNER),
         'effects': [{'op': 'XUN_ASSASSINATE'}]},
    ],
    'initial_state': {'level': 1},
}

# 莲华：成为其他角色【杀】的目标时摸一张，并按等级判定/由来源弃牌取消。
LIANHUA = {
    'listeners': [{
        'stage': 'TARGET_CONFIRMED',
        'optional': False,
        'when': expr('AND', expr('EQ', TARGET, OWNER), expr('NE', SOURCE, OWNER),
                     expr('IN', NAME, SLASH), expr('LIVING', OWNER)),
        'effects': [{'op': 'XUN_LIANHUA'}],
    }],
    'initial_state': {'level': 1},
}

# --- 曹婴 ---------------------------------------------------------------
# 凌人：出牌阶段限一次，使用【杀】或伤害类锦囊指定目标后猜测其手牌类别。
LINGREN = {
    'listeners': [
        {'stage': 'TARGET_CONFIRMED', 'optional': True, 'limit': 1,
         'limit_scope': 'PHASE',
         'when': expr('AND', expr('EQ', SOURCE, OWNER),
                      expr('XUN_LINGREN_READY', OWNER),
                      expr('NE', TARGET, OWNER), expr('LIVING', TARGET)),
         'effects': [{'op': 'XUN_LINGREN'}]},
        {'stage': 'TURN_START', 'optional': False, 'persistent_rule': True,
         'when': expr('XUN_LINGREN_RELEASE_READY', OWNER),
         'effects': [{'op': 'XUN_LINGREN_RELEASE'}]},
    ],
}

# 伏间：锁定技，结束阶段若全场均有手牌，随机观看一名其他角色的 X 张手牌。
FUJIAN = {
    'stage': 'PHASE_START_FINISH',
    'optional': False,
    'when': expr('XUN_FUJIAN_READY', OWNER),
    'effects': [{'op': 'XUN_FUJIAN'}],
}

# 奸雄（临时获得）：受到伤害后获得造成此伤害的牌。
JIANXIONG = {
    'stage': 'AFTER_DAMAGE',
    'optional': True,
    'when': expr('AND', expr('EQ', TARGET, OWNER),
                 expr('GT', expr('OBTAINABLE_DAMAGE_CARD_COUNT'), 0)),
    'effects': [{'op': 'GAIN_DAMAGE_SUBCARDS'}],
}

# 行殇（临时获得）：其他角色死亡时获得其所有牌。
XINGSHANG = {
    'stage': 'DEATH_CARD_DISPOSITION',
    'optional': True,
    'when': expr('XUN_XINGSHANG_READY', OWNER),
    'effects': [{'op': 'XUN_XINGSHANG'}],
}

# --- 李傕 ---------------------------------------------------------------
# 狼袭：准备阶段对一名体力不大于你的其他角色造成 0-2 点随机伤害。
LANGXI = {
    'stage': 'PHASE_START_PREPARE',
    'optional': True,
    'when': expr('AND', expr('EQ', SOURCE, OWNER), expr('XUN_LANGXI_READY', OWNER)),
    'effects': [{'op': 'XUN_LANGXI'}],
}

# 亦算：出牌阶段限一次，使用的锦囊牌进入弃牌堆时减 1 点体力上限并获得之。
YISUAN = {
    'listeners': [{
        'stage': 'AFTER_CARD_MOVE',
        'optional': True,
        'limit': 1,
        'limit_scope': 'PHASE',
        'when': expr('XUN_YISUAN_READY', OWNER),
        'effects': [{'op': 'XUN_YISUAN'}],
    }],
}

# --- 李通 ---------------------------------------------------------------
# 推锋：受到伤害后可将造成伤害的一张牌置于武将牌上；准备阶段获得全部“锋”、
# 摸等量的牌，且本回合多使用等量张【杀】。
TUIFENG = {
    'listeners': [
        {'stage': 'AFTER_DAMAGE', 'optional': True,
         'when': expr('XUN_FENG_READY', OWNER),
         'effects': [{'op': 'XUN_FENG_PLACE'}]},
        {'stage': 'PHASE_START_PREPARE', 'optional': False,
         'when': expr('AND', expr('EQ', SOURCE, OWNER),
                      expr('GT', expr('XUN_FENG_COUNT', OWNER), 0)),
         'effects': [{'op': 'XUN_FENG_HARVEST'}]},
    ],
}

# --- 毛玠 ---------------------------------------------------------------
# 秉清：出牌阶段使用牌结算结束后，记录本阶段尚未出现的花色，并按花色数执行效果。
BINGQING = {
    'listeners': [{
        'stage': 'CARD_USE_END',
        'optional': False,
        'when': expr('XUN_BINGQING_READY', OWNER),
        'effects': [{'op': 'XUN_BINGQING'}],
    }],
}

# --- 诸葛果 -------------------------------------------------------------
# 祈禳：装备牌置入装备区后，随机从牌堆获得一张锦囊牌。
QIRANG = {
    'listeners': [{
        'stage': 'AFTER_EQUIP',
        'optional': True,
        'when': expr('AND', expr('EQ', TARGET, OWNER), expr('XUN_QIRANG_READY', OWNER)),
        'effects': [{'op': 'XUN_QIRANG'}],
    }],
}

# 羽化：锁定技，弃牌阶段锦囊牌与装备牌不计入手牌数。
YUHUA = {
    'queries': [{'property': 'hand_limit_exempt_categories', 'value': ['锦囊牌', '装备牌']}],
}

# --- 鲁芝 ---------------------------------------------------------------
# 清忠：出牌阶段开始可摸两张，本阶段结束与手牌最少的角色交换手牌。
QINGZHONG = {
    'stage': 'PHASE_START_PLAY',
    'optional': True,
    'when': expr('EQ', SOURCE, OWNER),
    'effects': [{'op': 'XUN_QINGZHONG'}],
    'listeners': [{
        'stage': 'PHASE_END_PLAY',
        'optional': False,
        'when': expr('XUN_QINGZHONG_READY', OWNER),
        'effects': [{'op': 'XUN_QINGZHONG_SWAP'}],
    }],
}

# 卫境：每轮限一次，视为使用一张【杀】（出牌阶段）。【闪】的响应分支暂无法在
# 通用转化通道中表达（转化要求至少一张实体材料），见不确定清单。
WEIJING = {
    'active': True,
    'target': {'count': 1, 'other': True},
    'effects': [{'op': 'XUN_WEIJING_SLASH'}],
    'xun_round_limit': 1,
}

# --- 庞德公（本卦档案已复核，沿用同一 IR） ------------------------------
PINGCAI = {
    'active': True,
    'limit': 1,
    'limit_scope': 'PHASE',
    'target': {'min': 0, 'max': 3},
    'mode_choice': {
        'state_key': 'used_modes',
        'modes': [
            {'mode': '卧龙', 'targets': {'min': 1, 'max': 1}},
            {'mode': '凤雏', 'targets': {'min': 1, 'max': 3}},
            {'mode': '水镜', 'targets': {'min': 0, 'max': 0}, 'equipment_move': True},
            {'mode': '玄剑', 'targets': {'min': 1, 'max': 1}},
        ],
    },
    'mode_effects': {
        '卧龙': [{'op': 'DAMAGE', 'source': OWNER, 'target': expr('TARGET_AT', 0),
                  'amount': 1, 'nature': 'FIRE'}],
        '凤雏': [{'op': 'CHAIN_TARGETS', 'targets': ref('args.targets')}],
        '水镜': [{'op': 'MOVE_EQUIPMENT', 'equipment': ref('args.equipment'),
                  'destination': ref('args.destination')}],
        '玄剑': [{'op': 'DRAW', 'player': expr('TARGET_AT', 0), 'count': 1},
                 {'op': 'RECOVER', 'target': expr('TARGET_AT', 0), 'amount': 1}],
    },
    'effects': [{'op': 'EXECUTE_DECLARED_MODE'}],
    'listeners': [{
        'stage': 'PHASE_END_PLAY',
        'optional': True,
        'when': expr('AND', expr('EQ', ref('world.turn_state.actor'), OWNER),
                     expr('MODE_UNUSED_EXISTS')),
        'effects': [{'op': 'EXECUTE_DECLARED_MODE'}],
    }],
    'initial_state': {'used_modes': []},
}

YINSHI = {
    'kernel_constraints': {'delayed_trick_target_prohibited': True},
    'queries': [{'property': 'delayed_trick_target_prohibited', 'value': True}],
}

PROGRAMS = {
    'myriad.sunhanhua.chongxu': CHONGXU,
    'myriad.sunhanhua.miaojian': MIAOJIAN,
    'myriad.sunhanhua.lianhua': LIANHUA,
    'myriad.caoying.lingren': LINGREN,
    'myriad.caoying.fujian': FUJIAN,
    'myriad.caoying.jianxiong': JIANXIONG,
    'myriad.caoying.xingshang': XINGSHANG,
    'myriad.lijue.langxi': LANGXI,
    'myriad.lijue.yisuan': YISUAN,
    'myriad.litong.tuifeng': TUIFENG,
    'myriad.maojie.bingqing': BINGQING,
    'myriad.zhugeguo.qirang': QIRANG,
    'myriad.zhugeguo.yuhua': YUHUA,
    'myriad.luzhi.qingzhong': QINGZHONG,
    'myriad.luzhi.weijing': WEIJING,
    'myriad.pangdegong.pingcai': PINGCAI,
    'myriad.pangdegong.yinshi': YINSHI,
}
