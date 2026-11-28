PROGRAMS = {
    # 限定/杰/孙登 匡弼: 出牌阶段限一次，令一名其他角色将至多三张牌置于你的武将牌上，
    # 然后其摸一张牌；你的下回合开始时获得这些牌，然后该角色摸等量牌。
    'limited.sundeng.kuangbi': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'KUANGBI'}],
        'listeners': [
            {'stage': 'TURN_START', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'KUANGBI_RETURN'}]}],
    },
    # 限定/杰/张让 滔乱: 将一张牌当任意基本牌或普通锦囊牌使用（本局不可重复，
    # 且场上无人濒死），然后令一名其他角色交不同类型牌，否则失去1点体力且本回合失效。
    'limited.zhangrang.taoluan': {
        'active': True,
        'effects': [{'op': 'TAOLUAN'}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [
                 {'ref': 'event.payload.card_view.source_skill'}, {'ref': 'skill_id'}]},
             'effects': [{'op': 'TAOLUAN_FOLLOW'}]}],
    },
    # 限定/杰/徐氏 问卦: 任意角色的出牌阶段限一次，其交给拥有者一张牌，
    # 拥有者可置顶/底一张，然后双方从另一端各摸一张。
    'limited.xushi.wengua': {
        'listeners': [
            {'stage': 'PHASE_START_PLAY', 'optional': False, 'limit': 1, 'limit_scope': 'PHASE',
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'world.turn_state.actor'}]},
                 {'op': 'LIVING', 'args': [{'ref': 'event.source'}]}]},
             'effects': [{'op': 'WENGUA'}]}],
    },
    # 伏诛: 一名角色的结束阶段，若牌堆剩余不大于问卦次数20倍，
    # 可依次对其使用牌堆中的杀（不超过存活人数），然后重置问卦次数并洗牌。
    'limited.xushi.fuzhu': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
            {'op': 'COUNT_GE_MULTIPLE', 'args': [
                {'op': 'STATE_COUNT', 'args': [{'ref': 'owner'}, '#wengua_count']}, 20]}]},
        'effects': [{'op': 'FUZHU'}],
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'FUZHU_FLUSH'}]}],
    },
    # 限定/杰/李严 督粮: 出牌阶段限一次，获得一名其他角色一张手牌，然后其选择：
    # 1.观看牌堆顶两张并获得其中基本牌；2.下个摸牌阶段额外摸一张。
    'limited.liyan.dulang': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'target': {'other': True},
        'effects': [{'op': 'DULANG'}],
        'listeners': [
            {'stage': 'DRAW_MODIFY', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.payload.reason'}, 'phase_draw']},
             'effects': [{'op': 'DULANG_EXTRA'}]}],
    },
    # 腹鳞: 锁定技，弃牌阶段本回合获得的牌不计入手牌数。
    'limited.liyan.fulin': {
        'listeners': [
            {'stage': 'PHASE_START_DISCARD', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'FULIN'}]}],
    },
    # 限定/杰/秦宓 谏征: 其他角色使用【杀】指定他人时，若你在其攻击范围内，
    # 可将一张手牌置于牌堆顶，取消所有目标；若此杀不为黑色，你成为目标。
    'limited.qinmi.jianzheng': {
        'stage': 'TARGET_CONFIRMED', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
            {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                  ['杀', '火杀', '雷杀']]},
            {'op': 'IN_ATTACK_RANGE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'GT', 'args': [{'op': 'HAND_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
        'effects': [{'op': 'JIANZHENG'}],
    },
    # 专对: 用杀指定目标后可与其拼点，赢则其不能响应此杀；
    # 成为杀的目标后可与其拼点，赢则此杀对你无效。
    'limited.qinmi.zhuandui': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'NE', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'LIVING', 'args': [{'ref': 'event.target'}]},
                 {'op': 'GT', 'args': [{'op': 'HAND_COUNT',
                                        'args': [{'ref': 'event.target'}]}, 0]},
                 {'op': 'PINDIAN_AVAILABLE', 'args': [{'ref': 'owner'}]}]},
             'effects': [{'op': 'ZHUANDUI_ATTACK'}]},
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
                 {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                                       ['杀', '火杀', '雷杀']]},
                 {'op': 'GT', 'args': [{'op': 'HAND_COUNT',
                                        'args': [{'ref': 'event.source'}]}, 0]},
                 {'op': 'PINDIAN_AVAILABLE', 'args': [{'ref': 'owner'}]}]},
             'effects': [{'op': 'ZHUANDUI_DEFENSE'}]}],
    },
    # 天辩: 可用牌堆顶牌拼点；拼点牌为红桃时点数视为K。
    'limited.qinmi.tianbian': {
        'queries': [
            {'property': 'pindian_top_deck', 'value': True},
            {'property': 'pindian_heart_rank_k', 'value': True}],
    },
    # 限定/杰/蔡邕 辟撰: 使用黑色牌后或成为黑色牌目标后，可将牌堆顶一张牌
    # 置于武将牌上称为“书”（至多四张），每有一张书手牌上限+1。
    'limited.caiyong.bizhuan': {
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.color'}, 'black']},
                 {'op': 'GT', 'args': [4, {'op': 'SHU_COUNT', 'args': [{'ref': 'owner'}]}]}]},
             'effects': [{'op': 'BIZHUAN'}]},
            {'stage': 'AFTER_BECOME_TARGET', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
                 {'op': 'EQ', 'args': [{'ref': 'event.payload.card_view.color'}, 'black']},
                 {'op': 'GT', 'args': [4, {'op': 'SHU_COUNT', 'args': [{'ref': 'owner'}]}]}]},
             'effects': [{'op': 'BIZHUAN'}]}],
        'queries': [{'property': 'hand_limit', 'operation': 'ADD',
                     'value': {'op': 'SHU_COUNT', 'args': [{'ref': 'owner'}]}}],
    },
    # 通博: 摸牌阶段结束后，可用任意张手牌替换等量“书”；
    # 若书包含四种花色，将所有书交给任意名角色。
    'limited.caiyong.tongbo': {
        'stage': 'PHASE_END_DRAW', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'GT', 'args': [{'op': 'SHU_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
        'effects': [{'op': 'TONGBO'}],
    },
    # 限定/杰/薛综 复难: 其他角色响应你使用的牌时，可获得其使用或打出的牌。
    'limited.xuezong.funan': {
        'listeners': [
            {'stage': 'CARD_USE_END', 'optional': True,
             'when': {'op': 'RESPONSE_TO_OWNER_USE', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'FUNAN'}]},
            {'stage': 'PLAY_FINISHED', 'optional': True,
             'when': {'op': 'RESPONSE_TO_OWNER_USE', 'args': [{'ref': 'owner'}]},
             'effects': [{'op': 'FUNAN'}]}],
    },
    # 诫训: 结束阶段，可令一名其他角色摸X张（场上装备区与判定区方块牌数），
    # 然后弃Y张（此前发动该技能次数）。
    'limited.xuezong.jiexun': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'LIVING', 'args': [{'ref': 'event.source'}]}]},
        'effects': [{'op': 'JIEXUN'}],
    },
    # 限定/杰/郭皇后 矫诏: 出牌阶段限一次，展示一张手牌并声明一种基本牌或
    # 普通锦囊牌；直至你的下回合开始前，可将此牌当声明的牌使用（不能对自己使用）。
    'limited.guohuanghou.jiaozhao': {
        'active': True,
        'effects': [{'op': 'JIAOZHAO'}],
        'listeners': [
            {'stage': 'TURN_START', 'optional': False,
             'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
             'effects': [{'op': 'JIAOZHAO_RESET'}]}],
    },
    # 殚心: 当你受到1点伤害后，可以摸一张牌。
    'limited.guohuanghou.danxin': {
        'stage': 'AFTER_DAMAGE', 'optional': True,
        'when': {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
        'repeat': {'ref': 'event.payload.final_amount'},
        'effects': [{'op': 'DRAW', 'player': {'ref': 'owner'}, 'count': 1}],
    },
    # 限定/杰/黄皓 寝情: 结束阶段，可选择任意名攻击范围内含你的角色，
    # 依次弃其一张牌，然后其各摸一张；你摸X张（手牌数多于你的角色数）。
    'limited.huanghao.qingqing': {
        'stage': 'PHASE_START_FINISH', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'QINGQING_AVAILABLE', 'args': [{'ref': 'owner'}]}]},
        'effects': [{'op': 'QINGQING'}],
    },
    # 贿生: 当你受到其他角色造成的伤害时，可令其观看你任意数量的牌并选择：
    # 获得其中一张并防止此伤害，或弃置等量的牌。
    'limited.huanghao.huisheng': {
        'stage': 'DAMAGE_RECEIVING', 'optional': True,
        'when': {'op': 'AND', 'args': [
            {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
            {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
            {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
            {'op': 'GT', 'args': [{'op': 'OWN_CARD_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
        'effects': [{'op': 'HUISHENG'}],
    },
}
