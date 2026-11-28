"""一将成名系列技能程序。"""

PROGRAMS = {
    # 出牌阶段开始时，可以选一项：1 摸两张牌且本阶段不能使用杀；
    # 2 本阶段使用杀无距离限制且可以多使用一张杀。
    'yi.jiangcao.jiangchi': {
        'stage': 'PHASE_START_PLAY', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
        'effects': [{'op': 'JIANGCHI_MODE'}],
        'queries': [
            {'property': 'slash_distance_unlimited', 'when': {'op': 'JIANGCHI_MODE_TWO'}, 'value': True},
            {'property': 'slash_limit', 'when': {'op': 'JIANGCHI_MODE_TWO'}, 'operation': 'ADD', 'value': 1},
        ],
    },
    # 一名角色出牌阶段使用杀时，可以弃一张牌，令其本阶段可继续使用杀；红色杀则你摸一张。
    'annual.guanping.longyin': {
        'listeners': [
            {'stage': 'CARD_USE_CONFIRMED', 'optional': True,
             'when': {'op': 'USED_CARD_IS_SLASH'},
             'effects': [{'op': 'LONGYIN_CONTINUE'}]},
        ],
    },
    # 当你造成或受到伤害后，可以二选一：弃手牌数≥你的其他角色一张手牌，或令手牌数≤你的角色摸一张。
    'annual.quancong.yaoming': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': True,
             'when': {'op': 'DAMAGE_INVOLVES_OWNER'},
             'effects': [{'op': 'YAOMING_CHOICE'}]},
        ],
    },

    # ---- 一将·将1 ----
    # 凌统 旋风：弃牌阶段弃置过至少两张牌，或失去装备区的牌后，
    # 弃置至多两名其他角色的共计两张牌；回合内对其中一名造成1点伤害。
    'annual.lingtong.xuanfeng': {
        'listeners': [
            {'stage': 'PHASE_END_DISCARD', 'optional': True,
             'when': {'op': 'XUANFENG_DISCARD_READY', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'XUANFENG'}]},
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': {'op': 'XUANFENG_LOST_EQUIP', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'XUANFENG'}]},
        ]},
    # 吴国太 甘露：出牌阶段限一次，弃一张手牌，随机置入一张装备牌
    # 或移动场上一张装备牌。
    'annual.wuguotai.ganlu': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'cards': {'zones': ['HAND'], 'min': 1, 'max': 1},
        'costs': [{'op': 'DISCARD_SELECTED'}],
        'condition': {'op': 'GANLU_READY', 'args': [{'ref': 'owner'}]},
        'effects': [{'op': 'GANLU'}]},
    # 补益：一名角色进入濒死时，展示其一张手牌，非基本牌则弃置之并回复1点。
    'annual.wuguotai.buyi': {
        'listeners': [
            {'stage': 'DYING_ENTER', 'optional': True,
             'when': {'op': 'TARGET_HAS_HAND', 'args': []},
             'effects': [{'op': 'BUYI'}]}]},
    # 徐庶 无言：锁定技，受到锦囊牌造成的伤害时防止之。
    'annual.xushu.wuyan': {
        'listeners': [
            {'stage': 'DAMAGE_RECEIVING', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [
                     {'ref': 'event.payload.card_view.category'}, '锦囊牌']}]},
             'effects': [{'op': 'WUYAN'}]}]},
    # 举荐：结束阶段弃一张非基本牌，令一名角色选择摸两张或回复1点。
    'annual.xushu.jujian': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'JUJIAN_READY', 'args': [{'ref': 'owner'}]}]},
        'effects': [{'op': 'JUJIAN'}]},
    # 徐盛 破军：使用【杀】指定目标后，将其至多X张牌扣置于其武将牌旁
    # （X为其体力值），当前回合结束后其获得这些牌。
    'annual.xusheng.pojun': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'POJUN_READY', 'args': [{'ref': 'owner'}]}]},
             'effects': [{'op': 'POJUN'}]},
            {'stage': 'TURN_END', 'optional': False,
             'when': {'op': 'YI_ALWAYS', 'args': []},
             'effects': [{'op': 'POJUN_RETURN'}]}]},
    # 曹植 落英：其他角色的梅花牌因弃置或判定进入弃牌堆时获得之；
    # 以此法获得的梅花牌不计入手牌数。
    'annual.caozhi.luoying': {
        'listeners': [
            {'stage': 'AFTER_CARD_MOVE', 'optional': True,
             'when': {'op': 'LUOYING_READY', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'LUOYING'}]}],
        'queries': [
            {'property': 'hand_limit_exempt_cards',
             'value': {'op': 'LUOYING_EXEMPT', 'args': [
                 {'ref': 'owner'}, 'annual.caozhi.luoying']}}]},
    # 酒诗：可将一张梅花手牌当【酒】使用。
    'annual.caozhi.jiushi': {
        'conversion': {'zones': ['HAND'], 'count': 1, 'suit': 'club',
                       'outputs': ['酒']}},
    # 陈宫 明策：出牌阶段限一次，交给一名其他角色一张装备或【杀】，
    # 其视为对你指定的另一名角色使用【杀】或摸一张牌。
    'annual.chengong.mingce': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'condition': {'op': 'MINGCE_READY', 'args': [{'ref': 'owner'}]},
        'effects': [{'op': 'MINGCE'}]},
    # 智迟：锁定技，回合外受到伤害后，直到当前回合结束，
    # 【杀】和普通锦囊牌对你无效。
    'annual.chengong.zhichi': {
        'listeners': [
            {'stage': 'AFTER_DAMAGE', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'ZHICHI_OUTSIDE', 'args': [{'ref': 'owner'}]}]},
             'effects': [{'op': 'ZHICHI_MARK'}]},
            {'stage': 'AFTER_BECOME_TARGET', 'optional': False,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'ZHICHI_ACTIVE', 'args': [
                     {'ref': 'owner'}, 'annual.chengong.zhichi']},
                 {'op': 'ZHICHI_CARD', 'args': []}]},
             'effects': [{'op': 'TARGET_FLAG', 'field': 'effect_nullified',
                          'value': True}]},
            {'stage': 'TURN_END', 'optional': False,
             'when': {'op': 'YI_ALWAYS', 'args': []},
             'effects': [{'op': 'ZHICHI_CLEAR'}]}]},
    # 马谡 散谣：出牌阶段各限一次，弃一张牌并选择体力值最大或
    # 手牌数最多的角色，对其造成1点伤害。
    'annual.mashu.sanyao': {
        'active': True,
        'condition': {'op': 'SANYAO_READY', 'args': [{'ref': 'owner'}]},
        'effects': [{'op': 'SANYAO'}]},
    # 制蛮：当你对其他角色造成伤害时，可防止此伤害并获得其区域一张牌。
    'annual.mashu.zhiman': {
        'listeners': [
            {'stage': 'DAMAGE_CAUSING', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'TARGET_HAS_CARDS', 'args': []}]},
             'effects': [{'op': 'ZHIMAN'}]}]},
    # 高顺 陷阵：出牌阶段限一次，与一名角色拼点；赢则无视其防具且
    # 对其使用牌无距离和次数限制；没赢则本回合不能使用【杀】。
    'annual.gaoshun.xianzhen': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'XIANZHEN'}],
        'queries': [
            {'property': 'ignore_armor',
             'when': {'op': 'XIANZHEN_ARMOR', 'args': [
                 {'ref': 'owner'}, 'annual.gaoshun.xianzhen']},
             'value': True}]},
    # 禁酒：锁定技，你的【酒】只能当普通【杀】使用或打出；
    # 其他角色使用【酒】结算后你获得之；你的回合内其他角色不能使用【酒】。
    'annual.gaoshun.jinjiu': {
        'conversion': {'zones': ['HAND'], 'count': 1, 'names': ['酒'],
                       'outputs': ['杀'], 'category': '基本牌'},
        'queries': [
            {'property': 'turn_card_use_prohibited',
             'value': {'op': 'JINJIU_TURN_BAN', 'args': []}},
            {'property': 'self_card_use_prohibited',
             'value': {'op': 'JINJIU_SELF_BAN', 'args': []}}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'YI_ALWAYS', 'args': []},
             'effects': [{'op': 'JINJIU_GAIN'}]}]},
}
