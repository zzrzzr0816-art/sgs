PROGRAMS = {
    # 限定/玄/司马伷 避锋: 成为基本牌或普通锦囊牌的目标时，若目标数不大于4，
    # 可取消之；此牌结算结束后，无其他角色响应则失去1点体力，否则摸两张牌。
    'limited.simazhou.bifeng': {
        'listeners': [
            {'stage': 'TARGET_CONFIRMED', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
                 {'op': 'BIFENG_READY', 'args': []}]},
             'effects': [{'op': 'BIFENG'}]},
            {'stage': 'CARD_USE_END', 'optional': False,
             'when': {'op': 'BIFENG_WATCHED', 'args': []},
             'effects': [{'op': 'BIFENG_SETTLE'}]}],
    },
    # 宿望: 任意角色回合结束时，若其本回合使用牌选择过你为目标且你未受伤，
    # 将牌堆顶一张牌置于武将牌上；摸牌阶段可改为获得宿望牌，
    # 然后可令一名其他角色摸两张牌。
    'limited.simazhou.suwang': {
        'stage': 'TURN_END', 'optional': False,
        'when': {'op': 'SUWANG_READY', 'args': [{'ref': 'owner'}]},
        'effects': [{'op': 'SUWANG_MARK'}],
        'listeners': [
            {'stage': 'PHASE_START_DRAW', 'optional': True,
             'when': {'op': 'AND', 'args': [
                 {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
                 {'op': 'GT', 'args': [{'op': 'SHU_COUNT', 'args': [{'ref': 'owner'}]}, 0]}]},
             'effects': [{'op': 'SUWANG_DRAW'}]}],
    },
    # 限定/玄/李昭焦伯 佐佑: 出牌阶段限一次，二选一：
    # 1.令一名角色摸三张牌并弃两张手牌；2.令一名有手牌的角色弃一张手牌并获得1点护甲。
    'limited.lizhaojiaobo.zuoyou': {
        'active': True, 'limit': 1, 'limit_scope': 'PHASE',
        'effects': [{'op': 'ZUOYOU'}],
    },
    # 侍守: 锁定技，若佐佑选择其他角色为目标，其执行后你执行另一个效果。
    'limited.lizhaojiaobo.shishou': {
        'queries': [{'property': 'zuoyou_extra_branch', 'value': True}],
    },
}
