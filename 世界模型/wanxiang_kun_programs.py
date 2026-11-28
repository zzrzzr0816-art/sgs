"""万象·坤 技能程序（结构化 Skill IR）。"""

OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}
NAME = {'ref': 'event.payload.card_view.name'}
COLOR = {'ref': 'event.payload.card_view.color'}
CATEGORY = {'ref': 'event.payload.card_view.category'}
SLASH = ['杀', '火杀', '雷杀']
SKILL_HETAIHOU_QILUAN = 'myriad.何太后.skill_2'
SKILL_XINGGANNING_JINFAN = 'myriad.星甘宁.skill_1'
SKILL_MAYUNLU_FENGPO = 'myriad.马云騄.skill_1'
SKILL_ZHAO_YIZAN = 'myriad.赵统赵广.skill_1'
SKILL_ZHAO_LONGYUAN = 'myriad.赵统赵广.skill_2'


def _own_turn_when():
    return {'op': 'EQ', 'args': [{'ref': 'world.turn_state.actor'}, OWNER]}


PROGRAMS = {
    # 何太后 鸩毒：一名角色的出牌阶段开始时，可以弃一张手牌，令该角色视为使用【酒】；
    # 若该角色不是你，你对其造成1点伤害。
    'myriad.hetaihou.zhendu': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'GT', 'args': [{'op': 'HAND_COUNT', 'args': [OWNER]}, 0]},
        'effects': [{'op': 'ZHENDU'}]},

    # 何太后 戚乱：一名其他角色死亡后可以令自己在当前回合结束后摸一张牌；
    # 若该角色是你杀死的，改为摸三张牌。
    'myriad.hetaihou.qiluan': {
        'stage': 'DEATH_END', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [TARGET, OWNER]},
            {'op': 'LIVING', 'args': [OWNER]}]},
        'effects': [{'op': 'QILUAN_RECORD'}],
        'listeners': [
            {'stage': 'TURN_END', 'optional': False,
             'when': {'op': 'QILUAN_PENDING',
                      'args': [OWNER, SKILL_HETAIHOU_QILUAN]},
             'effects': [{'op': 'QILUAN_SETTLE'}]}]},

    # 星甘宁 锦帆：游戏开始时或弃牌阶段开始时将任意张手牌置于武将牌上为“铃”
    # （每种花色至多一张）；铃离开武将牌上时从牌堆获得一张同花色的牌。
    # 简化：出牌阶段开始时可将一张“铃”当基本牌使用，不使用响应打出时机。
    'myriad.xingganning.jinfan': {
        'listeners': [
            {'stage': 'MATCH_START', 'optional': True,
             'when': {'op': 'JINFAN_PLACE_READY', 'args': [OWNER]},
             'effects': [{'op': 'JINFAN_PLACE'}]},
            {'stage': 'PHASE_START_DISCARD', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'JINFAN_PLACE_READY', 'args': [OWNER]}]},
             'effects': [{'op': 'JINFAN_PLACE'}]},
            {'stage': 'PHASE_START_PLAY', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'JINFAN_USE_READY', 'args': [OWNER]}]},
             'effects': [{'op': 'JINFAN_USE'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': False,
             'when': {'op': 'JINFAN_LEAVE_READY', 'args': [OWNER]},
             'effects': [{'op': 'JINFAN_LEAVE_GAIN'}]}]},

    # 星甘宁 射却：一名其他角色的准备阶段，可对其使用一张无视距离和防具的【杀】。
    'myriad.xingganning.sheque': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [SOURCE, OWNER]},
            {'op': 'LIVING', 'args': [SOURCE]},
            {'op': 'HAS_SLASH_IN_HAND', 'args': [OWNER]}]},
        'effects': [{'op': 'SHEQUE'}]},

    # 星黄忠 势敌：锁定技。你的回合内距离-1、使用【杀】次数+1，黑色【杀】不可被响应；
    # 你的回合外其他角色计算与你的距离+1，你受到红色【杀】伤害后摸一张牌。
    # 简化：“回合外不能响应红色【杀】”未建模。
    'myriad.xinghuangzhong.shidi': {
        'queries': [
            {'property': 'distance', 'operation': 'ADD', 'value': -1,
             'when': _own_turn_when()},
            {'property': 'slash_limit', 'operation': 'ADD', 'value': 1,
             'when': _own_turn_when()}],
        'distance_rules': [{'incoming': True, 'value': 1}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]},
                 {'op': 'EQ', 'args': [COLOR, 'black']}]},
             'effects': [{'op': 'SHIDI_NO_DODGE'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [TARGET, OWNER]},
                 {'op': 'NE', 'args': [SOURCE, OWNER]},
                 {'op': 'NE', 'args': [{'ref': 'world.turn_state.actor'}, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]},
                 {'op': 'EQ', 'args': [COLOR, 'red']}]},
             'effects': [{'op': 'SHIDI_RED_DRAW'}]}]},

    # 星黄忠 义释：对其他角色造成伤害时，可令此伤害-1；
    # 其有装备牌则获得其一张装备牌，没有则弃置其一张牌并摸一张牌。
    'myriad.xinghuangzhong.yishi': {
        'stage': 'DAMAGE_CAUSING', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'NE', 'args': [TARGET, OWNER]},
            {'op': 'LIVING', 'args': [TARGET]},
            {'op': 'GT', 'args': [{'ref': 'event.payload.amount'}, 0]},
            {'op': 'YISHI_READY', 'args': []}]},
        'effects': [{'op': 'YISHI'}]},

    # 星黄忠 骑射：将一张装备牌当【酒】或任意【杀】使用；手牌上限+X（X为装备区牌数）。
    'myriad.xinghuangzhong.qishe': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'equip_virtual_outputs': ['杀', '火杀', '雷杀', '酒'],
        'effects': [{'op': 'QISHE'}],
        'queries': [
            {'property': 'hand_limit', 'operation': 'ADD',
             'value': {'op': 'EQUIPMENT_COUNT', 'args': [OWNER]}}]},

    # 甘夫人 淑慎：回复1点体力后，可令一名其他角色回复1点体力，或与其各摸一张牌。
    'myriad.ganfuren.shushen': {
        'stage': 'AFTER_RECOVER', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [TARGET, OWNER]},
            {'op': 'GT', 'args': [{'ref': 'event.payload.actual_amount'}, 0]}]},
        'effects': [{'op': 'SHUSHEN'}]},

    # 甘夫人 神智：准备阶段，若手牌数大于体力值，可弃一张手牌并回复1点体力。
    'myriad.ganfuren.shenzhi': {
        'stage': 'PHASE_START_PREPARE', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'GT', 'args': [{'op': 'HAND_COUNT', 'args': [OWNER]},
                                  {'op': 'HP', 'args': [OWNER]}]}]},
        'effects': [{'op': 'SHENZHI'}]},

    # 祖茂 引兵：弃牌阶段开始时可将任意张非基本牌置于武将牌上；
    # 受到【杀】或【决斗】造成的伤害后移去一张“引兵”并摸一张牌。
    'myriad.zumao.yinbing': {
        'listeners': [
            {'stage': 'PHASE_START_DISCARD', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'HAS_NON_BASIC_HAND', 'args': [OWNER]}]},
             'effects': [{'op': 'YINBING_PLACE'}]},
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'YINBING_DAMAGE_READY', 'args': [OWNER]},
             'effects': [{'op': 'YINBING_LOSS_DRAW'}]}]},

    # 祖茂 绝地：锁定技，准备阶段移去“引兵”牌后摸至体力上限，
    # 或令体力值不大于你的一名其他角色获得“引兵”牌，然后你回复1点并摸等量牌。
    'myriad.zumao.juedi': {
        'stage': 'PHASE_START_PREPARE', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'GT', 'args': [{'op': 'YINBING_COUNT', 'args': [OWNER]}, 0]}]},
        'effects': [{'op': 'JUEDI'}]},

    # 董允 秉正：弃牌阶段结束时，可令一名角色弃一张手牌或摸一张牌；
    # 若其手牌数等于体力值，你摸一张牌且可以交给其一张牌。
    'myriad.dongyun.bingzheng': {
        'stage': 'PHASE_END_DISCARD', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'BINGZHENG'}]},

    # 董允 舍宴：成为普通锦囊牌目标时，可为此牌增加或减少一个目标。
    'myriad.dongyun.sheyan': {
        'stage': 'BECOME_TARGET_CONFIRMING', 'optional': True,
        'when': {'op': 'SHEYAN_READY', 'args': [OWNER]},
        'effects': [{'op': 'SHEYAN'}]},

    # 赵统赵广 翊赞：将一张基本牌当任意基本牌使用（统一按二级处理）。
    # 简化：一级的两张牌（含一张基本牌）与响应打出时机未建模。
    'myriad.zhaotongzhaoguang.yizan': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1},
        'basic_virtual_outputs': ['杀', '火杀', '雷杀', '桃', '酒'],
        'effects': [{'op': 'YIZAN'}]},

    # 赵统赵广 龙渊：觉醒技，准备阶段若已累计发动三次“翊赞”则完成升级。
    'myriad.zhaotongzhaoguang.longyuan': {
        'stage': 'PHASE_START_PREPARE', 'optional': False,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'LONGYUAN_READY',
             'args': [OWNER, SKILL_ZHAO_YIZAN, SKILL_ZHAO_LONGYUAN]}]},
        'effects': [{'op': 'LONGYUAN_AWAKEN'}]},

    # 马云騄 凤魄：每回合使用第一张【杀】或【决斗】指定唯一目标后，若其有手牌，
    # 可以观看其手牌并选择摸X张牌或令此牌伤害+X（X为其方块手牌数，至少1）。
    'myriad.mayunlu.fengpo': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'limit': 1, 'limit_scope': 'TURN',
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'FENGPO_READY', 'args': []}]},
        'effects': [{'op': 'FENGPO'}],
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'FENGPO_BONUS_READY',
                  'args': [OWNER, SKILL_MAYUNLU_FENGPO]}]},
             'effects': [{'op': 'FENGPO_BONUS'}]}]},

    # 马云騄 马术：锁定技，你计算与其他角色的距离-1。
    'myriad.mayunlu.mashu': {
        'queries': [{'property': 'distance', 'operation': 'ADD', 'value': -1}]},
}
