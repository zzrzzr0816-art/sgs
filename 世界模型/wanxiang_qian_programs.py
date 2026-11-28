"""万象·乾 技能程序（结构化 Skill IR）。"""
OWNER = {'ref': 'owner'}
SOURCE = {'ref': 'event.source'}
TARGET = {'ref': 'event.target'}
NAME = {'ref': 'event.payload.card_view.name'}
CATEGORY = {'ref': 'event.payload.card_view.category'}
SLASH = ['杀', '火杀', '雷杀']

PROGRAMS = {
    # 关索 征南：每名角色限一次，一名角色进入濒死时摸三张并获得武圣/当先/制蛮之一。
    'myriad.guansuo.zhengnan': {
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': True,
             'when': {'op': 'ZHENGNAN_READY',
                      'args': [OWNER, 'myriad.guansuo.zhengnan']},
             'effects': [{'op': 'ZHENGNAN'}]}]},
    # 撷芳：锁定技，计算与其他角色的距离-X（X为女性角色数）。
    'myriad.guansuo.xiefang': {
        'queries': [{'property': 'distance', 'operation': 'ADD',
                     'value': {'op': 'FEMALE_COUNT', 'args': [OWNER]}}]},
    # 武圣：红色牌当【杀】；方块杀无距离限制。
    'myriad.guansuo.wusheng': {
        'conversion': {'zones': ['HAND', 'EQUIPMENT'], 'count': 1,
                       'color': 'red', 'outputs': ['杀']},
        'queries': [{'property': 'slash_distance_unlimited_suits',
                     'value': ['diamond']}]},
    # 当先：锁定技，回合开始从弃牌堆获得一张【杀】。
    'myriad.guansuo.dangxian': {
        'stage': 'TURN_START', 'optional': False,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'DANGXIAN'}]},
    # 制蛮：造成伤害时防止之，改为获得其区域一张牌。
    'myriad.guansuo.zhiman': {
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'NE', 'args': [TARGET, OWNER]},
                 {'op': 'TARGET_HAS_CARDS', 'args': []}]},
             'effects': [{'op': 'ZHIMAN'}]}]},

    # 刘琦 问计：出牌阶段开始令一名其他角色交给一张牌；
    # 本阶段同名牌不能被其他角色响应。
    'myriad.liuqi.wenji': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'WENJI_READY', 'args': [OWNER]}]},
        'effects': [{'op': 'WENJI'}],
        'listeners': [
            {'stage': 'CARD_USING', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'WENJI_NAME', 'args': [
                     OWNER, 'myriad.liuqi.wenji', NAME]}]},
             'effects': [{'op': 'WENJI_MARK'}]}]},
    # 屯江：结束阶段若本回合未指定其他角色为目标，摸X张（X为其他存活角色数）。
    'myriad.liuqi.tunjiang': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'TUNJIANG_READY', 'args': [OWNER, 'myriad.liuqi.tunjiang']}]},
        'effects': [{'op': 'TUNJIANG'}]},

    # 张星彩 甚贤：有角色因弃置失去基本牌后摸一张牌。
    'myriad.zhangxingcai.shenxian': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': {'op': 'SHENXIAN_READY', 'args': [OWNER]},
             'effects': [{'op': 'SHENXIAN'}]}]},
    # 枪舞：出牌阶段限一次，弃一张手牌；本回合点数更大的杀不计次数且无距离限制。
    'myriad.zhangxingcai.qiangwu': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'effects': [{'op': 'QIANGWU'}]},

    # 李丰 屯储：摸牌阶段无“粮”可额外摸两张，并可将任意张手牌置于武将牌上；
    # 有“粮”时不能使用【杀】。
    'myriad.lifeng.tunchu': {
        'stage': 'DRAW_MODIFY', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [TARGET, OWNER]},
            {'op': 'EQ', 'args': [{'ref': 'event.payload.reason'}, 'phase_draw']},
            {'op': 'EQ', 'args': [
                {'op': 'LIANG_COUNT',
                 'args': [OWNER, 'myriad.lifeng.tunchu']}, 0]}]},
        'effects': [{'op': 'EVENT_ADD', 'field': 'count', 'value': 2},
                    {'op': 'TUNCHU_FLAG'}],
        'queries': [{'property': 'self_card_use_prohibited',
                     'value': {'op': 'LIANG_BAN',
                               'args': [OWNER, 'myriad.lifeng.tunchu']}}],
        'listeners': [
            {'stage': 'DRAW_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [TARGET, OWNER]},
             'effects': [{'op': 'TUNCHU_STORE'}]}]},
    # 输粮：一名角色结束阶段，若其手牌小于体力，可弃一张“粮”令其摸两张。
    'myriad.lifeng.shuliang': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'SHULIANG_READY',
                 'args': [OWNER, 'myriad.lifeng.shuliang']},
        'effects': [{'op': 'SHULIANG'}]},

    # 王元姬 谦冲：锁定技，装备区颜色数不为1时本阶段使用牌无次数和距离限制。
    'myriad.wangyuanji.qianchong': {
        'queries': [{'property': 'turn_use_free',
                     'value': {'op': 'QIANCHONG_FREE',
                               'args': [OWNER, 'myriad.wangyuanji.qianchong']}}]},
    # 尚俭：任一角色结束阶段，若本回合失去的牌不大于体力，摸等量牌。
    'myriad.wangyuanji.shangjian': {
        'stage': 'PHASE_START_FINISH', 'optional': False,
        'when': {'op': 'SHANGJIAN_READY',
                 'args': [OWNER, 'myriad.wangyuanji.shangjian']},
        'effects': [{'op': 'SHANGJIAN'}]},
    # 帷幕：锁定技，装备区有黑色牌时不能被黑色锦囊牌指定为目标。
    'myriad.wangyuanji.weimu': {
        'queries': [{'property': 'black_trick_target_prohibited',
                     'value': {'op': 'WEIMU_ACTIVE',
                               'args': [OWNER, 'myriad.wangyuanji.weimu']}}]},
    # 明哲：装备区有红色牌时，回合外因使用/打出/弃置失去红色牌可摸一张。
    'myriad.wangyuanji.mingzhe': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': {'op': 'MINGZHE_READY',
                      'args': [OWNER, 'myriad.wangyuanji.mingzhe']},
             'effects': [{'op': 'MINGZHE'}]}]},

    # 诸葛恪 傲才：回合外可观看牌堆顶两张，使用或打出其中一张所需基本牌。
    'myriad.zhugeke.aocai': {
        'listeners': [
            {'stage': 'RESPONSE_WINDOW_OPEN', 'optional': True,
             'when': {'op': 'AOCAI_READY', 'args': [OWNER]},
             'effects': [{'op': 'AOCAI'}]}]},
    # 黩武：出牌阶段，弃置X张牌（X为目标体力且至少1）对其造成1点伤害；
    # 若其因此濒死，你失去1点体力且此技能本回合失效。
    'myriad.zhugeke.duwu': {
        'active': True,
        'condition': {'op': 'DUWU_READY', 'args': [OWNER, 'myriad.zhugeke.duwu']},
        'target': {'other': True},
        'effects': [{'op': 'DUWU'}]},

    # 霍峻 伺怠：限定技，将所有基本手牌当作一张无次数限制的普通杀使用。
    'myriad.huojun.sidai': {
        'active': True, 'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'condition': {'op': 'SIDAI_READY', 'args': [OWNER]},
        'effects': [{'op': 'SIDAI'}],
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'SIDAI_MAXHP'}]},
            {'stage': 'RESPONSE_WINDOW_OPEN', 'optional': False,
             'when': {'op': 'ALWAYS', 'args': []},
             'effects': [{'op': 'SIDAI_COST'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
             'effects': [{'op': 'SIDAI_CLEAR'}]}]},
    # 竭御：结束阶段从弃牌堆随机获得X个牌名各一张
    # （X=3-上次竭御后成为伤害牌目标次数，至少1）。
    'myriad.huojun.jieyu': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'EQ', 'args': [SOURCE, OWNER]},
        'effects': [{'op': 'JIEYU'}],
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [TARGET, OWNER]},
                 {'op': 'NE', 'args': [SOURCE, OWNER]}]},
             'effects': [{'op': 'JIEYU_HIT'}]}]},

    # 鲍三娘 武娘：使用或打出【杀】时，可获得一名其他角色区域一张牌；
    # 若如此做，其摸一张牌，姓名含“关索”的角色摸一张牌。
    'myriad.baosanniang.wuniang': {
        'listeners': [
            {'stage': 'CARD_USING', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]}]},
             'effects': [{'op': 'WUNIANG'}]},
            {'stage': 'AFTER_RESPONSE', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [SOURCE, OWNER]},
                 {'op': 'IN', 'args': [NAME, SLASH]}]},
             'effects': [{'op': 'WUNIANG'}]}]},
    # 许身：限定技，脱离濒死后回复1点体力；若关索不在场，可令一名其他角色
    # 用关索替换武将牌并摸三张牌。
    'myriad.baosanniang.xushen': {
        'limited': True, 'limit': 1, 'limit_scope': 'MATCH',
        'listeners': [
            {'stage': 'DYING_EXIT', 'optional': True,
             'limit': 1, 'limit_scope': 'MATCH',
             'when': {'op': 'EQ', 'args': [TARGET, OWNER]},
             'effects': [{'op': 'XUSHEN'}]}]},
    # 镇南：成为多目标锦囊牌的目标后，可对一名其他角色造成1点伤害。
    'myriad.baosanniang.zhennan': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [TARGET, OWNER]},
                 {'op': 'ZHENNAN_READY', 'args': [OWNER]}]},
             'effects': [{'op': 'ZHENNAN'}]}]},

    # 邓芝 急盟：出牌阶段开始获得一名其他角色一张牌，然后交给其X张牌
    # （X为当前体力值）。
    'myriad.dengzhi.jimeng': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'JIMENG_READY', 'args': [OWNER]}]},
        'effects': [{'op': 'JIMENG'}]},
    # 率言：弃牌阶段开始若手牌大于1，展示所有手牌并令一名其他角色交给一张牌。
    'myriad.dengzhi.shuaiyan': {
        'stage': 'PHASE_START_DISCARD', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [SOURCE, OWNER]},
            {'op': 'SHUAIYAN_READY', 'args': [OWNER]}]},
        'effects': [{'op': 'SHUAIYAN'}]},
}
