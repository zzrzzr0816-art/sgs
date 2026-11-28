"""子请求识别：选牌/响应/技能支付/目标/按钮 → frame['subrequest'] + ltk 输入包。"""
from pathlib import Path

import pytest

from 屏幕桥接.subrequest import (build_subrequest, feed_line,
                                  build_panel_subrequest)

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / '对局记录/实机识屏_20261128_005549'


def card(name, suit='spade', number=7, status='RECOGNIZED', selected=False,
         left=10, top=664):
    return {'name': name, 'suit': suit, 'rank': number, 'number': number,
            'status': status, 'selected': selected, 'raised': selected,
            'left': left, 'top': top}


def button(label, cid=None, center=(154, 522)):
    return {'id': cid or label, 'label_zh': label, 'center': list(center)}


def board():
    return {'TOP': {'general_name': '张飞', 'relationship': 'ENEMY',
                    'target': [218, 180]},
            'LEFT': {'general_name': '周瑜', 'relationship': 'ENEMY',
                     'target': [78, 375]},
            'RIGHT': {'general_name': '吕布', 'relationship': 'ALLY',
                      'target': [360, 375]},
            'SELF': {'general_name': '张角', 'relationship': 'SELF',
                     'target': [361, 673]}}


def frame(**overrides):
    base = {'number': 100, 'stage': 'PLAY', 'source_sha256': 'x' * 64,
            'own_seat': 2, 'self_turn': True, 'board': board(),
            'hand': [], 'controls': [], 'public_cards': [], 'ocr_extra': {}}
    base.update(overrides)
    return base


# ---- 换牌/按钮 ---------------------------------------------------------
def test_mulligan_buttons_options_and_evidence():
    fr = frame(stage='MULLIGAN', self_turn=False,
               controls=[button('保留手牌', 'keep_hand'),
                         button('更换手牌', 'change_hand')],
               ocr_extra={'play_prompt': '是否更换手牌？（本局共可换1次）'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'BUTTONS'
    assert {row['button'] for row in sub['options']} == {'保留手牌', '更换手牌'}
    assert sub['confidence'] >= 0.8
    assert sub['evidence']['frame'] == 100
    assert sub['input'] is None  # 未看到选择，不编输入


def test_button_panel_confirm_has_choice_option():
    fr = frame(stage='PROMPT_PANEL', self_turn=False,
               controls=[button('确定', 'panel_confirm'),
                         button('取消', 'panel_cancel')],
               ocr_extra={'play_prompt': '是否确认使用？'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'CONFIRM'
    assert {row['button'] for row in sub['options']} == {'确定', '取消'}


# ---- 选牌/弃牌 ---------------------------------------------------------
def test_discard_selection_inputs_selected_cards():
    fr = frame(stage='DISCARD_SELECTION', self_turn=True, discard_count=2,
               controls=[button('确定', 'panel_confirm')],
               hand=[card('杀', selected=True), card('闪', 'diamond', 3, selected=True)],
               ocr_extra={'play_prompt': '请弃牌2张'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'SELECT_CARD'
    assert len(sub['selected']) == 2
    package = sub['input']
    assert package['reply'] == 'card'
    assert package['card']['name'] == '杀'
    assert package['card']['suit'] == 'spade' and package['card']['number'] == 7
    assert [row['name'] for row in package['cards']] == ['杀', '闪']
    assert package['evidence_frame'] == 100
    assert package['tentative'] is False


def test_discard_selection_without_enough_selected_has_no_input():
    fr = frame(stage='DISCARD_SELECTION', discard_count=3,
               controls=[button('确定')],
               hand=[card('杀', selected=True), card('闪', 'diamond', 3)],
               ocr_extra={'play_prompt': '请弃牌3张'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'SELECT_CARD'
    assert sub['input'] is None


# ---- 响应牌（无懈/闪） -------------------------------------------------
def test_response_card_wuxie_selected_with_panel_gives_input():
    fr = frame(stage='PROMPT_PANEL', self_turn=False,
               controls=[button('确定'), button('取消')],
               hand=[card('无懈可击', 'heart', 1, selected=True)],
               ocr_extra={'play_prompt': '过河拆桥对张角即将生效是否无懈可击？'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'RESPONSE_CARD'
    package = sub['input']
    assert package['card'] == {'name': '无懈可击', 'suit': 'heart', 'number': 1}
    assert package['tentative'] is False
    assert sub['selected'][0]['name'] == '无懈可击'


def test_response_card_selected_without_buttons_is_tentative():
    fr = frame(stage='UNKNOWN', self_turn=False,
               hand=[card('无懈可击', 'diamond', 12, selected=True)],
               ocr_extra={'play_prompt': '万箭齐发对华雄即将生效是否无懈'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'RESPONSE_CARD'
    assert sub['input']['tentative'] is True


def test_response_request_without_matching_card_has_no_input():
    fr = frame(stage='PROMPT_PANEL', self_turn=False,
               controls=[button('确定'), button('取消')],
               hand=[card('杀', 'club', 9, selected=True)],
               ocr_extra={'play_prompt': '请出1张闪'},
               requested_response=['闪'])
    sub = build_subrequest(fr)
    # 手牌里没有可确认的“闪”：宁可 NONE（带原因），也不拿“杀”充数。
    assert sub['kind'] == 'NONE'
    assert sub['input'] is None
    assert sub['options'] == []


# ---- 选目标 -----------------------------------------------------------
def test_target_selection_uses_confirmed_selected_targets():
    fr = frame(stage='SELECT_TARGET', public_cards=[{'name': '杀', 'suit': 'spade',
                                                     'rank': 10, 'center': [213, 414]}],
               selected_targets=['LEFT'],
               ocr_extra={'play_prompt': '请选择杀的目标'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'SELECT_TARGET'
    assert {'target': 1} in sub['selected']
    package = sub['input']
    assert package['targets'] == [1]
    assert package['card'] == {'name': '杀', 'suit': 'spade', 'number': 10}
    assert {row['target'] for row in sub['options']} == {1, 3, 4, 2}


def test_target_selection_without_selected_target_has_no_input():
    fr = frame(stage='PLAY', self_turn=True,
               ocr_extra={'play_prompt': '请选择杀的目标'},
               controls=[button('确定'), button('取消')])
    sub = build_subrequest(fr)
    assert sub['kind'] == 'SELECT_TARGET'
    assert sub['input'] is None
    assert sub['options']


# ---- 技能 -------------------------------------------------------------
def test_skill_prompt_confirmed_skill_gives_skill_input():
    fr = frame(stage='SKILL_PROMPT', self_turn=True,
               controls=[button('确定'), button('取消')],
               hand=[card('杀', 'club', 3, selected=True)],
               skill_prompt={'name': '强袭', 'status': 'CANDIDATE'},
               ocr_extra={'play_prompt': '是否发动强袭？'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'SKILL_PROMPT'
    package = sub['input']
    assert package['reply'] == 'skill'
    assert package['skill'] == '强袭'
    assert package['cards'][0]['name'] == '杀'


def test_skill_prompt_candidate_without_prompt_name_has_no_input():
    fr = frame(stage='SKILL_PROMPT', self_turn=True,
               controls=[button('确定'), button('取消')],
               skill_prompt={'name': '强袭', 'status': 'CANDIDATE'},
               ocr_extra={'play_prompt': '请选目标'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'SKILL_PROMPT'
    assert sub['input'] is None


# ---- 出牌阶段可选项 / 无证据 ------------------------------------------
def test_play_open_choice_lists_hand_and_end_button():
    fr = frame(stage='PLAY', self_turn=True,
               controls=[button('确定', 'panel_confirm'),
                         button('结束出牌', 'play_right_button')],
               hand=[card('杀'), card('闪', 'diamond', 3)],
               ocr_extra={'play_prompt': '当前应当你出牌了'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'CHOICE'
    options = sub['options']
    assert any(row.get('card', {}).get('name') == '杀' for row in options)
    assert any(row.get('button') == '结束出牌' for row in options)
    assert sub['input'] is None


def test_no_evidence_means_none_without_options():
    fr = frame(stage='UNKNOWN', self_turn=False, hand=[], controls=[],
               ocr_extra={'play_prompt': '0简单电脑0'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'NONE'
    assert sub['options'] == []
    assert sub['input'] is None


def test_unrecognized_hand_cards_are_not_offered():
    fr = frame(stage='DISCARD_SELECTION', discard_count=1,
               controls=[button('确定')],
               hand=[card(None, status='UNKNOWN', selected=True)],
               ocr_extra={'play_prompt': '请弃牌1张'})
    sub = build_subrequest(fr)
    assert sub['kind'] == 'NONE' or sub['options'] == []


# ---- shadow 输入文件行 / recognition 兜底 -----------------------------
def test_feed_line_matches_shadow_subrequest_file_format():
    fr = frame(stage='DISCARD_SELECTION', discard_count=1,
               controls=[button('确定')], hand=[card('杀', selected=True)],
               ocr_extra={'play_prompt': '请弃牌1张'})
    sub = build_subrequest(fr)
    line = feed_line(sub, fr)
    assert line['frame'] == 100
    assert line['seat'] == 2
    assert line['input']['reply'] == 'card'
    assert 'evidence_frame' in line['input']


def test_panel_subrequest_fallback_from_recognition_report():
    report = {'stage': 'SELECT_CARD', 'prompt_text': '请选择一张牌',
              'controls': [{'id': 'panel_confirm', 'label_zh': '确定',
                            'center': [154, 522]},
                           {'id': 'panel_cancel', 'label_zh': '取消',
                            'center': [274, 522]}],
              'source_sha256': 'y' * 64, 'size': [431, 788]}
    sub = build_panel_subrequest(report)
    assert sub['kind'] == 'SELECT_CARD'
    assert sub['confidence'] <= 0.6  # 面板级兜底，不冒充完整识别
    assert any(row.get('button') == '确定' for row in sub['options'])


# ---- 真实帧回放（录制会话） -------------------------------------------
@pytest.fixture(scope='module')
def frames():
    path = SESSION / 'observations.jsonl'
    if not path.exists():
        pytest.skip('真实会话数据缺失')
    wanted = {1415: 'MULLIGAN', 1431: 'PROMPT_PANEL', 1478: 'PLAY',
              1481: 'PLAY', 1508: 'DISCARD_SELECTION'}
    found = {}
    with path.open(encoding='utf-8') as handle:
        for line in handle:
            import json
            fr = json.loads(line)
            if fr.get('number') in wanted:
                found[fr['number']] = fr
    return found


def test_real_frames_each_request_kind_is_observable(frames):
    mulligan = build_subrequest(frames[1415])
    assert mulligan['kind'] == 'BUTTONS'
    response = build_subrequest(frames[1431])
    assert response['kind'] == 'RESPONSE_CARD'
    play = build_subrequest(frames[1478])
    assert play['kind'] == 'CHOICE'
    target = build_subrequest(frames[1481])
    assert target['kind'] == 'SELECT_TARGET'
    discard = build_subrequest(frames[1508])
    assert discard['kind'] == 'SELECT_CARD'


def test_real_response_frame_gives_wuxie_input(frames):
    sub = build_subrequest(frames[1431])
    names = [row.get('card', {}).get('name') for row in sub['options']]
    assert '无懈可击' in names
    assert sub['input']['card']['name'] == '无懈可击'
    assert sub['input']['evidence_frame'] == 1431
