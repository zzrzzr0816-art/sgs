"""响应 / 弃牌窗口的决策入口（纯函数，默认不接线）。

设计见 `文档资料/响应弃牌窗口接算法包_设计.md`。要点：

* 候选只来自**已确认手牌**（`status == 'RECOGNIZED'`）∩ 画面要求的牌名，
  绝不猜牌、绝不猜身份；
* 没有任何“唯一正确”的判据时返回 WAIT（多张可响应牌且没有价值函数 → 不取舍）；
* 不修改 `world`、不修改 `frame`、不写文件、不联网；
* 产出的是 canonical action 形状，交给 `UiPilot._world_action_plan` 映射成点击
  （它自己还会再校验手牌/目标/按钮，缺一即 WAIT）。

接线阶段（P2）才由 `WorldSession.decide()` 调用，并用 `SGS_RESPONSE_ALGORITHM=1` 控制。
"""
from __future__ import annotations

COMMIT_LABELS = ('确定', '确认', '出牌', '结束出牌')
CANCEL_LABELS = ('取消', '不发动', '放弃', '不出')
# 这些来源的弃牌张数是本地推算的，不是屏幕事实，不能驱动弃牌决策。
DERIVED_DISCARD_SOURCES = frozenset({'HAND_MINUS_SELF_HP', 'DERIVED'})


def _confirmed_hand(frame):
    hand = frame.get('hand') if isinstance(frame, dict) else None
    return [card for card in (hand or ())
            if isinstance(card, dict) and card.get('status') == 'RECOGNIZED'
            and card.get('name')]


def _controls(frame):
    return [row for row in (frame.get('controls') or ()) if isinstance(row, dict)]


def _has_commit_affordance(frame):
    for row in _controls(frame):
        if row.get('label_zh') in COMMIT_LABELS and row.get('enabled') is not False:
            return True
    return False


def _has_decline_affordance(frame):
    """响应窗口一定提供“放弃/取消”；自己的出牌阶段只有出牌/结束，没有取消。

    这条用来区分“真的要我们响应”和“提示文字里出现 响应/无懈 但其实是我们自己的回合”。
    """
    for row in _controls(frame):
        if row.get('label_zh') in CANCEL_LABELS and row.get('enabled') is not False:
            return True
    return False


def _requested_cards(frame):
    context = frame.get('turn_context') if isinstance(frame, dict) else None
    if isinstance(context, dict):
        requested = context.get('requested_cards')
        if requested:
            return [str(name) for name in requested if name]
    return [str(name) for name in (frame.get('requested_response') or ()) if name]


def _card_descriptor(card):
    return {'name': card.get('name'), 'left': card.get('left'),
            'top': card.get('top'), 'center': list(card.get('center') or ()),
            'selected': bool(card.get('selected'))}


def _wait(reason, **extra):
    result = {'status': 'WAIT', 'reason': reason, 'source': 'RESPONSE_POLICY',
              'canonical_action': None}
    result.update(extra)
    return result


def build_response_choice(frame, *, subrequest=None, value_fn=None):
    """响应窗口 → 选中一张已确认的响应牌，或 WAIT。

    ``value_fn(card) -> float`` 表示“这张牌有多值得保留”；提供时选**价值最低**的一张
    （最舍得打出去）。没有提供时只有“候选唯一”才能决策。
    """
    if not isinstance(frame, dict):
        return _wait('没有可用的画面帧')
    if isinstance(subrequest, dict) and subrequest.get('kind') not in ('RESPONSE_CARD', None):
        return _wait(f"当前请求不是响应牌（{subrequest.get('kind')}）")
    requested = _requested_cards(frame)
    if not requested:
        return _wait('没有已确认的响应请求')
    hand = _confirmed_hand(frame)
    candidates = [card for card in hand if str(card.get('name')) in requested]
    if not candidates:
        return _wait('已确认手牌里没有可响应的牌',
                     requested=requested,
                     hand_names=[card.get('name') for card in hand])
    if not _has_commit_affordance(frame):
        return _wait('画面没有可用的确定/出牌按钮，不做响应', requested=requested)
    if not _has_decline_affordance(frame):
        # 自己的出牌阶段也有“出牌/确定”，但没有“取消/不发动”；响应窗口才有。
        return _wait('画面没有放弃/取消按钮，不是响应窗口，不做响应',
                     requested=requested)
    if len(candidates) > 1:
        if value_fn is None:
            return _wait('多张牌都能响应，且没有价值函数，不做取舍',
                         requested=requested,
                         candidates=[_card_descriptor(card) for card in candidates])
        scored = []
        for card in candidates:
            try:
                value = float(value_fn(card))
            except Exception:
                return _wait('价值函数计算失败，不做取舍', requested=requested)
            scored.append((value, card))
        scored.sort(key=lambda item: item[0])
        best_value, best_card = scored[0]
        second_value = scored[1][0]
        if abs(second_value - best_value) < 1e-6:
            return _wait('候选牌价值相同，无法区分', requested=requested,
                         candidates=[_card_descriptor(card) for card in candidates])
        chosen = best_card
    else:
        chosen = candidates[0]
    name = str(chosen.get('name'))
    descriptor = _card_descriptor(chosen)
    return {
        'status': 'RESPONSE_CHOICE',
        'source': 'RESPONSE_POLICY',
        'reason': f'从 {len(candidates)} 张已确认响应牌中选择 {name}',
        'requested': requested,
        'candidates': [_card_descriptor(card) for card in candidates],
        'card': descriptor,
        'action_label': name,
        'canonical_action': {
            'type': 'RESPOND',
            'parameters': {'name': name, 'uid': chosen.get('uid')},
            'card_name': name,
        },
        'evidence': {'requested': requested, 'card': descriptor,
                     'frame': frame.get('number')},
    }


def build_discard_choice(frame, *, subrequest=None, value_fn=None):
    """弃牌窗口 → 选出应当弃置的牌，或 WAIT。

    只有“画面读到的弃牌张数”才可作为依据；`discard_count_source` 属于推算来源时
    直接 WAIT（推算值不是屏幕事实）。
    """
    if not isinstance(frame, dict):
        return _wait('没有可用的画面帧')
    if isinstance(subrequest, dict) and subrequest.get('kind') not in ('SELECT_CARD', None):
        return _wait(f"当前请求不是选牌/弃牌（{subrequest.get('kind')}）")
    source = frame.get('discard_count_source')
    if source in DERIVED_DISCARD_SOURCES:
        return _wait(f'弃牌张数来自推算（{source}），不作为屏幕事实', )
    required = frame.get('discard_count')
    if not isinstance(required, int) or required <= 0:
        return _wait('没有已确认的弃牌张数')
    hand = _confirmed_hand(frame)
    if not hand:
        return _wait('手牌尚未完整确认')
    if required > len(hand):
        return _wait(f'需要弃 {required} 张，但只确认到 {len(hand)} 张手牌')
    if required == len(hand):
        chosen = list(hand)
    elif required == 1 and len(hand) == 1:
        chosen = list(hand)
    elif value_fn is None:
        return _wait('弃牌张数不足以唯一确定，且没有价值函数，不做取舍',
                     required=required,
                     candidates=[_card_descriptor(card) for card in hand])
    else:
        scored = []
        for card in hand:
            try:
                scored.append((float(value_fn(card)), card))
            except Exception:
                return _wait('价值函数计算失败，不做取舍')
        scored.sort(key=lambda item: item[0])
        chosen = [card for _, card in scored[:required]]
        if len(chosen) != required:
            return _wait('候选牌不足以完成弃牌')
    descriptors = [_card_descriptor(card) for card in chosen]
    return {
        'status': 'DISCARD_CHOICE',
        'source': 'RESPONSE_POLICY',
        'reason': f'弃置 {len(descriptors)} 张已确认手牌',
        'required': required,
        'cards': descriptors,
        'action_label': '',
        'canonical_action': {
            'type': 'DISCARD',
            'parameters': {'names': [descriptor['name'] for descriptor in descriptors]},
        },
        'evidence': {'discard_count': required, 'discard_count_source': source,
                     'frame': frame.get('number')},
    }
