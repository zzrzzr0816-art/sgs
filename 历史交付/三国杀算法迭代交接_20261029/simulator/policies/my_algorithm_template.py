# -*- coding: utf-8 -*-
"""自定义算法模板。

放一个 .py 到本目录（policies/），GUI 点"刷新算法"即可出现在下拉列表里。
必須定义：
    NAME  —— 显示在下拉框里的名字
    build(**kwargs) —— 返回策略对象
策略对象必须提供：
    .name         —— 日志里显示的驱动名
    .choose(world, player, actions) —— 返回 (选中的action, 任意report或None)

可用接口（只读使用，别改世界）：
    world.observe(player)                  —— 该玩家的观察（含可见手牌/公开信息）
    world.legal_actions(player)            —— 合法动作列表
    actions[i]['type'/'operation'/'parameters']
下面模板演示：把当前手牌里的装备优先穿上的启发式，否则调 play_policy。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # D:\sgs

NAME = '我的算法（模板示例：先穿装备）'


class MyPolicy:
    name = '模板示例'

    def choose(self, world, player, actions):
        # 示例逻辑：优先找 USE_CARD 且无目标的动作（通常是给自己穿装备/用无中）
        for a in actions:
            if a['type'] == 'USE_CARD' and not a['parameters'].get('targets'):
                uid = a['parameters'].get('uid')
                c = world.cards.get(uid)
                if c is not None and getattr(c, 'category', '') in ('武器', '防具', '坐骑'):
                    return a, None
        # 其余情况交给仓库自带启发式
        from decision_engine.play_policy import choose_action
        obs = world.observe(player)
        return choose_action(obs, actions)


def build(**kwargs):
    return MyPolicy()
