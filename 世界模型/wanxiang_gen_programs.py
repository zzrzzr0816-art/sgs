"""万象·艮 技能程序（结构化 Skill IR）。"""
from .standard_runtime import ref, expr, OWNER, SOURCE, TARGET

PROGRAMS = {
    # 周鲂 断发：出牌阶段，可以弃置任意张黑色牌并摸等量牌
    # （每阶段弃置总数不得超过体力上限）。
    'myriad.zhoufang.duanfa': {
        'active': True,
        'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1,
                  'max': 'AVAILABLE', 'color': 'black'},
        'effects': [{'op': 'DUANFA'}],
    },
    # 周鲂 诱敌：结束阶段，令一名其他角色弃置你一张手牌；
    # 非黑色你摸一张，非杀你获得其一张牌。
    'myriad.zhoufang.youdi': {
        'listeners': [
            {'stage': 'PHASE_START_FINISH', 'optional': True,
             'when': expr('EQ', SOURCE, OWNER),
             'effects': [{'op': 'YOUDI'}]},
        ],
    },
}
