# -*- coding: utf-8 -*-
"""动作合法性校验与保守回退。"""


def action_id(action):
    if isinstance(action, dict):
        return action.get('action_id')
    return getattr(action, 'action_id', None)


def same_action(left, right):
    if left is None or right is None:
        return False
    lid, rid = action_id(left), action_id(right)
    if lid is not None and rid is not None:
        return lid == rid and _type(left) == _type(right)
    return left == right


def _type(action):
    if isinstance(action, dict):
        return action.get('type')
    return getattr(action, 'type', None)


def pick_legal(action, actions):
    """返回 actions 中与 action 对应的元素；不合法返回 None。"""
    if action is None:
        return None
    for candidate in actions:
        if same_action(action, candidate):
            return candidate
    return None


def fallback_action(observation, actions):
    """基础评分不可用时的保守选择；只从合法动作里挑，不构造动作。

    顺序：响应/救援/弃牌优先（窗口必须回应），否则结束出牌阶段，
    再否则取 action_id 最小的一个，保证对局继续且结果确定。
    """
    by_type = {}
    for action in actions:
        by_type.setdefault(_type(action), []).append(action)
    for kind in ('RESPOND', 'RESCUE', 'DISCARD', 'PASS'):
        group = by_type.get(kind)
        if group:
            return min(group, key=lambda a: str(action_id(a)))
    if by_type.get('END_PLAY_PHASE'):
        return by_type['END_PLAY_PHASE'][0]
    return min(actions, key=lambda a: str(action_id(a)))
