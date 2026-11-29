# -*- coding: utf-8 -*-
"""技能/提示窗口点击链路：确认发动 → 费用/选牌 → 选目标 → 确定。

覆盖：
* 修复前“只会点取消”：PROMPT_PANEL/SKILL_PROMPT 帧应优先走确认/选牌/目标链路；
* 按钮坐标必须来自 frame['controls']，不得使用固定坐标；
* 无证据时 WAIT，响应窗口无牌才取消；
* 用 对局记录/实机识屏_20261128_185023、_190042 的真实录制帧做离线回放验收。
"""
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from 屏幕桥接.ui_policy import (CANCEL_LABELS, CONFIRM_LABELS, UiPilot,
                                 _required_card_count)

ROOT = Path(__file__).resolve().parents[1]
RUNS = ('实机识屏_20261128_185023', '实机识屏_20261128_190042')
PROMPT_STAGES = ('SKILL_PROMPT', 'PROMPT_PANEL')


def card(name='杀', suit='spade', rank=7, center=(80, 729), **extra):
    row = {'name': name, 'suit': suit, 'rank': rank, 'status': 'RECOGNIZED',
           'center': list(center), 'left': center[0] - 10, 'top': center[1] - 65,
           'selected': False, 'visible_width': 86}
    row.update(extra)
    return row


def panel_frame(**changes):
    frame = {
        'stage': 'PROMPT_PANEL', 'source_sha256': 'fixture-sha',
        'prompt': '', 'hand_complete': True,
        'controls': [
            {'id': 'panel_confirm', 'label_zh': '确定', 'center': [154, 522],
             'enabled': True, 'source': 'TEMPLATE'},
            {'id': 'panel_cancel', 'label_zh': '取消', 'center': [274, 522],
             'source': 'TEMPLATE'},
        ],
        'hand': [card('过河拆桥', 'club', 3, (21, 729)),
                 card('杀', 'spade', 7, (80, 729)),
                 card('闪', 'diamond', 7, (140, 729))],
        'board': {
            'TOP': {'hp': 4, 'relationship': 'ALLY', 'target': [218, 180]},
            'LEFT': {'hp': 3, 'relationship': 'ENEMY', 'target': [78, 375]},
            'SELF': {'hp': 4, 'relationship': 'SELF', 'target': [361, 673]},
            'RIGHT': {'hp': 4, 'relationship': 'ENEMY', 'target': [360, 375]},
        },
        'prompt_observation': {
            'prompt_text': '', 'prompt_class': 'PROMPT', 'timing': None,
            'cost_type': None, 'target': None, 'options': ['确定', '取消'],
            'status': 'PROMPT'},
        'skill_window': {'skill': '强袭', 'actor': 'SELF', 'status': 'CONFIRMED',
                         'phase': 'PROMPT', 'text': '', 'frames': [1, 2]},
    }
    frame.update(changes)
    return frame


def skill_window(name='强袭', actor='SELF', status='CONFIRMED', phase='PROMPT',
                 text=''):
    return {'skill': name, 'actor': actor, 'status': status, 'phase': phase,
            'text': text, 'frames': [1, 2]}


# ---- 1. skill confirmation ------------------------------------------------

def test_skill_prompt_confirms_activation_instead_of_cancelling():
    frame = panel_frame(prompt='是否发动强袭', prompt_observation={
        'prompt_text': '是否发动强袭', 'prompt_class': 'ITEM_DESCRIPTION',
        'cost_type': None, 'target': None, 'options': ['确定', '取消']})
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK'
    assert plan['action_kind'] == 'SKILL'
    assert plan['step'] == 'CONFIRM'
    assert plan['expect'] == 'STAGE_CHANGED'
    assert plan['point'] == [154, 522]
    assert plan['point_source']['kind'] == 'CONTROL'
    assert plan['point_source']['control_id'] == 'panel_confirm'
    assert plan['object_id'] == 'control:panel_confirm'
    assert plan['skill'] == '强袭'


@pytest.mark.parametrize('label', ['发动', '确定发动', '发动技能', '使用', '确认'])
def test_activation_uses_any_recognized_confirm_label(label):
    frame = panel_frame(prompt='是否发动强袭', prompt_observation={
        'prompt_text': '是否发动强袭', 'prompt_class': 'ITEM_DESCRIPTION'})
    frame['controls'] = [
        {'id': 'skill_go', 'label_zh': label, 'center': [140, 500], 'enabled': True},
        {'id': 'skill_no', 'label_zh': '取消', 'center': [300, 500]}]
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['point'] == [140, 500]  # 来自 controls，不是固定坐标
    assert plan['point_source']['control_id'] == 'skill_go'


def test_skill_prompt_without_confirm_button_waits_instead_of_cancelling():
    frame = panel_frame(prompt='是否发动强袭', prompt_observation={
        'prompt_text': '是否发动强袭', 'prompt_class': 'ITEM_DESCRIPTION'})
    frame['controls'] = [
        {'id': 'panel_cancel', 'label_zh': '取消', 'center': [274, 522]}]
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'
    assert 'control:cancel' not in str(plan.get('blocked_by'))


def test_opponent_skill_prompt_never_activated():
    frame = panel_frame(prompt='是否发动敌方技能', skill_window=skill_window(
        '离间', actor='LEFT'),
        prompt_observation={'prompt_text': '是否发动敌方技能',
                            'prompt_class': 'ITEM_DESCRIPTION'})
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'


def test_unknown_prompt_without_evidence_is_not_cancelled():
    frame = panel_frame(prompt='某个未知提示', skill_window=None,
                        prompt_observation={'prompt_text': '某个未知提示',
                                            'prompt_class': 'ITEM_DESCRIPTION'})
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'


# ---- 2. card cost / selection window -------------------------------------

def test_cost_window_selects_confirmed_card_then_confirms():
    frame = panel_frame(prompt='请弃牌1张', prompt_observation={
        'prompt_text': '请弃牌1张', 'prompt_class': 'SELECT_CARD',
        'timing': 'SELECT', 'cost_type': 'CARD'})
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['action_kind'] == 'SKILL'
    assert plan['point'] == [21, 729]  # 保留价值最低的已确认手牌
    assert plan['point_source']['kind'] == 'CARD_BBOX'
    assert plan['expect'] == 'CARD_SELECTED'

    after = panel_frame(prompt='请弃牌1张',
                        prompt_observation={'prompt_text': '请弃牌1张',
                                            'prompt_class': 'SELECT_CARD',
                                            'cost_type': 'CARD'})
    after['hand'][0]['selected'] = True
    plan = UiPilot().plan(after)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['point'] == [154, 522]
    assert plan['expect'] == 'STAGE_CHANGED'


def test_cost_window_with_incomplete_hand_still_selects_known_card():
    # 未知槽位不影响选已知费用牌：只要已确认牌够数量就继续。
    frame = panel_frame(prompt='请弃牌1张', hand_complete=False,
                        prompt_observation={'prompt_text': '请弃牌1张',
                                            'prompt_class': 'SELECT_CARD',
                                            'cost_type': 'CARD'})
    frame['hand'].append(card(None, None, None, (200, 729), status='UNKNOWN'))
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'


def test_hp_cost_window_confirms_without_picking_cards():
    frame = panel_frame(prompt='你可以失去1点体力，令此杀伤害+1',
                        skill_window=skill_window('强袭'),
                        prompt_observation={'prompt_text': '你可以失去1点体力',
                                            'prompt_class': 'ITEM_DESCRIPTION'})
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['action_kind'] == 'SKILL'
    assert plan['point_source']['control_id'] == 'panel_confirm'


def test_required_card_count_reads_prompt_numbers():
    assert _required_card_count('请弃牌1张') == 1
    assert _required_card_count('请选择2张牌') == 2
    assert _required_card_count('请弃一张牌') == 1
    assert _required_card_count('是否发动强袭') is None


# ---- 3. target window -----------------------------------------------------

def test_target_window_clicks_unique_confirmed_target_from_target_line():
    frame = panel_frame(stage='SELECT_TARGET', prompt='请选择目标',
                        skill_window=skill_window('强袭', phase='SELECT_TARGET'),
                        prompt_observation={'prompt_text': '请选择目标',
                                            'prompt_class': 'SELECT_TARGET',
                                            'target': 'OTHER'},
                        target_lines=[{'from': [120, 420], 'to': [355, 380],
                                       'length': 240.0}])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_TARGET'
    assert plan['action_kind'] == 'SKILL'
    assert plan['target'] == 'RIGHT'
    assert plan['point'] == [360, 375]
    assert plan['point_source']['kind'] == 'TARGET_ANCHOR'
    assert plan['point_source']['line']['to'] == [355, 380]

    chosen = panel_frame(stage='SELECT_TARGET', prompt='请选择目标',
                         skill_window=skill_window('强袭', phase='SELECT_TARGET'),
                         prompt_observation={'prompt_text': '请选择目标',
                                             'prompt_class': 'SELECT_TARGET'},
                         selected_targets=['RIGHT'])
    plan = UiPilot().plan(chosen)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['point'] == [154, 522]


def test_target_window_tries_ranked_candidate_when_ambiguous():
    # 目标线缺失但有敌人锚点：按“距离可读≤1优先，其次体力低”依次尝试目标；
    # 选中证据由执行器验证，未选中不会确认。
    frame = panel_frame(stage='SELECT_TARGET', prompt='请选择目标',
                        skill_window=skill_window('强袭', phase='SELECT_TARGET'),
                        prompt_observation={'prompt_text': '请选择目标',
                                            'prompt_class': 'SELECT_TARGET'},
                        target_lines=[])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_TARGET'
    assert plan.get('point') in ([78, 375], [218, 180], [360, 375])


def test_target_window_without_any_enemy_waits():
    frame = panel_frame(stage='SELECT_TARGET', prompt='请选择目标',
                        skill_window=skill_window('强袭', phase='SELECT_TARGET'),
                        prompt_observation={'prompt_text': '请选择目标',
                                            'prompt_class': 'SELECT_TARGET'},
                        target_lines=[])
    for role, row in (frame.get('board') or {}).items():
        if isinstance(row, dict):
            row['relationship'] = 'ALLY'
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'
    assert 'target_evidence' in plan['blocked_by']


# ---- 4. response window keeps current behaviour --------------------------

def test_response_panel_selects_requested_card_then_confirm():
    frame = panel_frame(prompt='请出1张杀', requested_response=['杀', '火杀', '雷杀'],
                        prompt_observation={'prompt_text': '请出1张杀',
                                            'prompt_class': 'RESPONSE_CARD'})
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['action_kind'] == 'RESPOND'
    assert plan['point'] == [80, 729]
    selected = panel_frame(prompt='请出1张杀', requested_response=['杀', '火杀', '雷杀'],
                           prompt_observation={'prompt_text': '请出1张杀',
                                               'prompt_class': 'RESPONSE_CARD'})
    selected['hand'][1]['selected'] = True
    plan = UiPilot().plan(selected)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['point'] == [154, 522]


def test_response_panel_without_card_waits_unless_hand_is_trusted_complete():
    no_card = panel_frame(prompt='请出1张闪', requested_response=['闪'],
                          prompt_observation={'prompt_text': '请出1张闪',
                                              'prompt_class': 'RESPONSE_CARD'})
    no_card['hand'] = [card('过河拆桥', 'club', 3, (21, 729)),
                       card('杀', 'spade', 7, (80, 729))]
    # 识别不到闪且没有可信“完整手牌”标记 → 可能是漏识别，禁止直接取消。
    plan = UiPilot().plan(no_card)
    assert plan['kind'] == 'WAIT'
    assert plan['blocked_by'] == ['response_evidence']
    evidence = plan['response_evidence']
    assert evidence['hand_complete'] is True
    assert evidence['recognized'] == 0
    assert evidence['requested'] == ['闪']
    assert [(name, status) for name, status in evidence['hand']] == [
        ('过河拆桥', 'RECOGNIZED'), ('杀', 'RECOGNIZED')]

    partial = panel_frame(prompt='请出1张闪', requested_response=['闪'],
                          hand_complete=False,
                          prompt_observation={'prompt_text': '请出1张闪',
                                              'prompt_class': 'RESPONSE_CARD'})
    partial['hand'] = [card('过河拆桥', 'club', 3, (21, 729)),
                       card(None, None, None, (200, 729), status='UNKNOWN')]
    plan = UiPilot().plan(partial)
    assert plan['kind'] == 'WAIT'

    # 只有画面给出可信完整标记时，才允许“确实没有该牌 → 取消”，并记录证据。
    trusted = json.loads(json.dumps(no_card))
    trusted['hand_complete_trusted'] = True
    plan = UiPilot().plan(trusted)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'PASS'
    assert plan['point'] == [274, 522]  # 取消按钮来自 controls
    assert plan['point_source']['control_id'] == 'panel_cancel'
    assert plan['response_evidence']['hand_complete'] is True
    assert plan['response_evidence']['hand_readable'] is True


def test_prompt_without_any_button_waits():
    frame = panel_frame(prompt='请选择1张牌', controls=[],
                        prompt_observation={'prompt_text': '请选择1张牌',
                                            'prompt_class': 'SELECT_CARD',
                                            'cost_type': 'CARD'})
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'


# ---- 5. real recorded frames acceptance ----------------------------------

def _scan_prompt_frames(run, stages=PROMPT_STAGES):
    path = ROOT / '对局记录' / run / 'observations.jsonl'
    if not path.exists():
        return ()
    rows = []
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if '"stage"' not in line:
                continue
            if not any(f'"stage": "{stage}"' in line for stage in stages):
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return tuple(rows)


def _classify(plan):
    if plan.get('kind') != 'CLICK':
        return 'WAIT'
    step = plan.get('step')
    if step in ('PASS', 'CANCEL'):
        return 'CANCEL'
    if step in ('CONFIRM', 'SELECT_CARD', 'SELECT_TARGET'):
        return 'CHAIN'
    return 'OTHER_CLICK'


@pytest.mark.parametrize('run', RUNS)
def test_recorded_prompt_frames_are_mostly_click_chains(run):
    frames = _scan_prompt_frames(run)
    if not frames:
        pytest.skip(f'缺少真实录制帧：{run}')
    counts = Counter()
    for frame in frames:
        counts[_classify(UiPilot().plan(frame))] += 1
    total = sum(counts.values())
    chain_ratio = counts['CHAIN'] / total
    cancel_ratio = counts['CANCEL'] / total
    assert chain_ratio >= 0.70, (run, chain_ratio, dict(counts))
    assert cancel_ratio <= 0.20, (run, cancel_ratio, dict(counts))
    assert counts['CHAIN'] + counts['CANCEL'] + counts['WAIT'] == total


# ---- 6. prompt sentence wins over skill banner (191126) ------------------

NULLIFICATION_RUN = '实机识屏_20261128_191126'


def test_nullification_panel_selects_nullification_card_before_confirm():
    frame = panel_frame(
        prompt='决斗对黄月英即将生效 是否使用无懈可击？',
        prompt_observation={'prompt_text': '决斗对黄月英即将生效 是否使用无懈可击？',
                            'prompt_class': 'NULLIFICATION', 'timing': 'SELECT'},
        skill_window=skill_window('裸衣'),
        hand=[card('杀', 'spade', 7, (21, 729)),
              card('闪', 'heart', 2, (80, 729)),
              card('紫骍', 'spade', 5, (140, 729)),
              card('无懈可击', 'club', 4, (200, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK'
    assert plan['step'] == 'SELECT_CARD'  # 不是 CONFIRM
    assert plan['action_kind'] == 'RESPOND'
    assert plan['response_card'] == '无懈可击'
    assert plan['point'] == [200, 729]
    assert plan['point_source']['kind'] == 'CARD_BBOX'

    selected = panel_frame(
        prompt='决斗对黄月英即将生效 是否使用无懈可击？',
        prompt_observation={'prompt_text': '决斗对黄月英即将生效 是否使用无懈可击？',
                            'prompt_class': 'NULLIFICATION', 'timing': 'SELECT'},
        skill_window=skill_window('裸衣'),
        hand=[card('杀', 'spade', 7, (21, 729)),
              card('无懈可击', 'club', 4, (200, 729), selected=True)])
    plan = UiPilot().plan(selected)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['action_kind'] == 'RESPOND'
    assert plan['point'] == [154, 522]


def test_garbled_nullification_text_still_selects_confirmed_card():
    frame = panel_frame(prompt='过河拆桥对黄月英即将生效是艹无',
                        prompt_observation={'prompt_text': None,
                                            'prompt_class': None},
                        skill_window=skill_window('裸衣'),
                        hand=[card('杀', 'spade', 7, (21, 729)),
                              card('无懈可击', 'club', 4, (200, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['response_card'] == '无懈可击'
    assert plan['point'] == [200, 729]


def test_explicit_card_use_prompt_beats_skill_banner():
    frame = panel_frame(prompt='是否使用【杀】响应',
                        prompt_observation={'prompt_text': '是否使用【杀】响应',
                                            'prompt_class': None},
                        skill_window=skill_window('裸衣'),
                        hand=[card('杀', 'spade', 7, (21, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['response_card'] == '杀'


def test_skill_activation_prompt_for_qimou_still_confirms():
    frame = panel_frame(prompt='是否发动奇谋',
                        prompt_observation={'prompt_text': '是否发动奇谋',
                                            'prompt_class': 'ITEM_DESCRIPTION'},
                        skill_window=skill_window('奇谋'))
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['action_kind'] == 'SKILL'
    assert plan['skill'] == '奇谋'


def _scan_prompt_frames_exact(run):
    path = ROOT / '对局记录' / run / 'observations.jsonl'
    if not path.exists():
        return ()
    frames = []
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if '"stage"' not in line:
                continue
            try:
                frame = json.loads(line)
            except json.JSONDecodeError:
                continue
            if frame.get('stage') in PROMPT_STAGES:
                frames.append(frame)
    return tuple(frames)


def _nullification_frame(frame):
    observation = frame.get('prompt_observation') or {}
    blob = (frame.get('prompt') or '') + str(observation.get('prompt_text') or '')
    return (observation.get('prompt_class') == 'NULLIFICATION'
            or '即将生效' in blob or '无懈' in blob)


@pytest.mark.skipif(not (ROOT / '对局记录' / NULLIFICATION_RUN).exists(),
                    reason='缺少 191126 实机录制')
def test_recorded_nullification_panels_select_card_not_confirm():
    frames = _scan_prompt_frames_exact(NULLIFICATION_RUN)
    assert frames, '缺少 191126 提示面板帧'
    panels = [frame for frame in frames if _nullification_frame(frame)]
    assert len(panels) >= 50
    wrong_confirm = 0
    select_card = 0
    for frame in panels:
        plan = UiPilot().plan(frame)
        assert plan['kind'] == 'CLICK', (frame.get('number'), plan)
        assert plan['step'] in ('SELECT_CARD', 'CONFIRM')
        if plan['step'] == 'CONFIRM' and plan['action_kind'] == 'SKILL':
            wrong_confirm += 1
        if plan['step'] == 'SELECT_CARD' and plan.get('action_kind') == 'RESPOND':
            select_card += 1
    assert wrong_confirm == 0
    assert select_card / len(panels) >= 0.90
    # 旧记录里同形面板有 100 次错误 CONFIRM(SKILL)，新计划已全部转为选牌链路。
    old_wrong = sum(1 for frame in panels
                    if (frame.get('plan') or {}).get('step') == 'CONFIRM'
                    and (frame.get('plan') or {}).get('action_kind') == 'SKILL')
    assert old_wrong >= 90
    # frame 2766/2767：先点无懈可击，而不是点确定。
    by_number = {frame.get('number'): frame for frame in frames}
    for number in (2766, 2767):
        if number not in by_number:
            continue
        plan = UiPilot().plan(by_number[number])
        assert plan['step'] == 'SELECT_CARD'
        assert plan['response_card'] == '无懈可击'
        assert plan['point'] == [200, 729]
        selected = json.loads(json.dumps(by_number[number]))
        for row in selected['hand']:
            row['selected'] = row.get('name') == '无懈可击'
        follow = UiPilot().plan(selected)
        assert follow['step'] == 'CONFIRM' and follow['action_kind'] == 'RESPOND'


def test_recorded_skill_confirm_and_cost_frames_have_traceable_points():
    frames = {frame.get('number'): frame
              for frame in _scan_prompt_frames('实机识屏_20261128_185023')}
    if not frames:
        pytest.skip('缺少实机识屏_20261128_185023 录制帧')
    # 6858: 裸衣确认窗口 -> 点“确定”（按钮中心来自 controls）
    confirm = UiPilot().plan(frames[6858])
    assert confirm['kind'] == 'CLICK' and confirm['step'] == 'CONFIRM'
    assert confirm['action_kind'] == 'SKILL'
    control = next(c for c in frames[6858]['controls'] if c['id'] == 'panel_confirm')
    assert confirm['point'] == [int(round(control['center'][0])),
                                int(round(control['center'][1]))]
    assert confirm['point_source']['frame_sha256'] == frames[6858]['source_sha256']
    # 7114: 响应窗口 -> 选“杀”
    respond = UiPilot().plan(frames[7114])
    assert respond['kind'] == 'CLICK' and respond['action_kind'] == 'RESPOND'
    assert respond['step'] == 'SELECT_CARD'
    # 7359: 费用/选牌窗口 -> 选一张已确认手牌
    cost = UiPilot().plan(frames[7359])
    assert cost['kind'] == 'CLICK' and cost['action_kind'] == 'SKILL'
    assert cost['step'] == 'SELECT_CARD'
    assert cost['point_source']['kind'] == 'CARD_BBOX'
    # 7053: 手牌未读全，但已确认牌够选 -> 选择已知费用牌（不猜未知槽位）
    plan_7053 = UiPilot().plan(frames[7053])
    assert plan_7053['kind'] == 'CLICK' and plan_7053['step'] == 'SELECT_CARD'
    assert plan_7053['point_source']['kind'] == 'CARD_BBOX'


def test_recorded_skill_sequence_activate_cost_confirm_and_effect_evidence():
    frames = {frame.get('number'): frame
              for frame in _scan_prompt_frames('实机识屏_20261128_185023')}
    if not frames:
        pytest.skip('缺少实机识屏_20261128_185023 录制帧')
    steps = []
    # 1) 确认发动：裸衣确认窗口点“确定”
    activate = UiPilot().plan(frames[6858])
    steps.append(('ACTIVATE', activate['step'], activate['point'],
                  activate['point_source']['control_id']))
    assert activate['kind'] == 'CLICK' and activate['step'] == 'CONFIRM'
    # 2) 选费用牌：同一技能窗口的“请选择1张牌”点已确认手牌
    pick = UiPilot().plan(frames[7359])
    steps.append(('SELECT_COST', pick['step'], pick['point'],
                  pick['point_source']['kind']))
    assert pick['kind'] == 'CLICK' and pick['step'] == 'SELECT_CARD'
    # 3) 费用牌选中后的下一帧（用真实帧复制并标记选中）点“确定”
    after = json.loads(json.dumps(frames[7359]))
    chosen_left = pick['point_source']['left']
    for row in after['hand']:
        row['selected'] = row.get('left') == chosen_left
    confirm = UiPilot().plan(after)
    steps.append(('CONFIRM_COST', confirm['step'], confirm['point'],
                  confirm['point_source']['control_id']))
    assert confirm['kind'] == 'CLICK' and confirm['step'] == 'CONFIRM'
    # 4) 效果证据：录制帧 skill_events 中的 SKILL_RESULT（伤害行）
    results = [event for event in frames[7392].get('skill_events') or ()
               if event.get('event') == 'SKILL_RESULT']
    assert results, '录制帧缺少 SKILL_RESULT 效果证据'
    payload = results[-1]['payload']
    assert payload['row_kind'] in ('DAMAGE', 'LOST', 'GAIN', 'HEAL')
    assert '受到' in payload['row_text']
    assert [row[0] for row in steps] == ['ACTIVATE', 'SELECT_COST', 'CONFIRM_COST']
