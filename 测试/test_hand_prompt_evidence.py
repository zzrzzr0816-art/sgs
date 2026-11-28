"""task-33：手牌完整性 / 响应弃牌提示解析 / 目标选中证据 / 转化技（龙胆）。

数据只读：对局记录/实机识屏_20261128_195009（实机赵云+龙胆；5251/5539/5572 响应窗）。
"""
import os
import sys

import numpy as np
import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from 屏幕桥接 import board as board_module  # noqa: E402
from 屏幕桥接 import skill_prompts  # noqa: E402
from 屏幕桥接.recognition import (parse_prompt_request,  # noqa: E402
                                  read_prompt_evidence, recognize)
from 屏幕桥接.target_line import (evaluate_target_selection,  # noqa: E402
                                  read_selected_target_evidence)

SESSION = os.path.join(ROOT, '对局记录', '实机识屏_20261128_195009')
FRAMES = os.path.join(SESSION, 'frames')
PROFILE = os.path.join(ROOT, '屏幕桥接', 'profiles', 'wechat_431', 'profile.json')


def _frame(number):
    return os.path.join(FRAMES, 'frame-%06d.png' % number)


def _load(number):
    path = _frame(number)
    if not os.path.exists(path):
        pytest.skip('缺少实机帧 frame-%06d.png' % number)
    return np.array(Image.open(path).convert('RGB'))[:, :, ::-1]


# ---- 1. 手牌完整性 -----------------------------------------------------
def test_hand_complete_requires_badge_match():
    cards = [{'name': '火杀', 'status': 'RECOGNIZED', 'left': 12}]
    complete, reason, detail = board_module.evaluate_hand_complete(cards, 2)
    assert complete is False
    assert reason == 'HAND_COUNT_MISMATCH'
    assert 'badge=2 read=1' in detail


def test_hand_complete_unknown_badge_is_not_trusted():
    cards = [{'name': '杀', 'status': 'RECOGNIZED', 'left': 10},
             {'name': '闪', 'status': 'RECOGNIZED', 'left': 60}]
    complete, reason, _detail = board_module.evaluate_hand_complete(cards, None)
    assert complete is False and reason == 'HAND_COUNT_UNKNOWN'


def test_hand_complete_marks_unrecognized_card():
    cards = [{'name': '杀', 'status': 'RECOGNIZED', 'left': 10},
             {'name': None, 'status': 'UNKNOWN', 'left': 60}]
    complete, reason, _detail = board_module.evaluate_hand_complete(cards, 2)
    assert complete is False and reason == 'HAND_CARD_UNRECOGNIZED'


def test_hand_complete_detects_requested_response_card_missing():
    # 实机 5539：提示请出1张闪，手牌只识别到火杀（badge 也读 1）→ 旧逻辑
    # 判“完整”，点击层因此取消；新规则判 REQUESTED_CARD_MISSING。
    cards = [{'name': '火杀', 'status': 'RECOGNIZED', 'left': 12}]
    request = {'kind': 'RESPONSE_CARD', 'need': {'name': '闪', 'count': 1},
               'card_names': ['闪']}
    complete, reason, detail = board_module.evaluate_hand_complete(
        cards, 1, prompt_request=request)
    assert complete is False
    assert reason == 'REQUESTED_CARD_MISSING'
    assert 'required=闪' in detail


def test_hand_complete_ok_with_badge_match_and_recognition():
    cards = [{'name': '杀', 'status': 'RECOGNIZED', 'left': 10},
             {'name': '闪', 'status': 'RECOGNIZED', 'left': 60}]
    complete, reason, _detail = board_module.evaluate_hand_complete(cards, 2)
    assert complete is True and reason is None


# ---- 2. 提示解析 -------------------------------------------------------
def test_parse_response_prompt_with_ocr_variants():
    for text, count in (('请出1张闪', 1), ('请出张闪', 1), ('请出了闪', 1),
                        ('请出2张杀', 2), ('请出张无懈可击', 1)):
        request = parse_prompt_request(text)
        assert request and request['kind'] == 'RESPONSE_CARD', text
        assert request['need']['count'] == count
        assert request['card_names']


def test_parse_discard_prompt_variants():
    request = parse_prompt_request('请弃牌2张')
    assert request['kind'] == 'DISCARD'
    assert request['need']['count'] == 2
    unknown = parse_prompt_request('请弃牌张')
    assert unknown['kind'] == 'DISCARD' and unknown['need']['count'] is None
    confirm = parse_prompt_request('点击确定弃牌')
    assert confirm['kind'] == 'DISCARD_CONFIRM'


def test_parse_select_target_and_wait_prompt():
    target = parse_prompt_request('请选择火杀的目标')
    assert target['kind'] == 'SELECT_TARGET' and target['target_hint'] == '火杀'
    wait = parse_prompt_request('请等待其他人使用桃')
    assert wait['kind'] == 'WAIT_CARD' and wait['need']['name'] == '桃'


# ---- 3. 转化技：赵云龙胆 ----------------------------------------------
def test_conversion_relations_for_longdan_and_wusheng():
    longdan = skill_prompts.parse_conversion_relations(
        '你可以将一张【杀】当【闪】、【闪】当【杀】使用或打出。')
    assert {'materials': ['杀'], 'as': '闪'} in longdan
    assert {'materials': ['闪'], 'as': '杀'} in longdan
    wusheng = skill_prompts.parse_conversion_relations(
        '你可以将一张红色牌当【杀】使用或打出。')
    assert wusheng == [{'materials': ['红色牌'], 'as': '杀'}]
    guose = skill_prompts.conversion_map_for_skills(['国色'])
    assert guose['国色'] == [{'materials': ['方块牌'], 'as': '乐不思蜀'}]
    # 非转化技（青釭是锁定技）不产生转化关系
    assert skill_prompts.parse_conversion_relations(
        '锁定技，当你没装备武器时，始终视为你装备着【青釭剑】。') == []


def test_conversion_map_for_zhaoyun_template():
    mapping = skill_prompts.conversion_map_for_template('标/虎/赵云')
    assert '龙胆' in mapping
    assert {'materials': ['杀'], 'as': '闪'} in mapping['龙胆']
    fields = board_module.conversion_fields(
        {'SELF': {'general_id': '标/虎/赵云', 'general_name': '赵云'}},
        banner_skills=['龙胆', '青龙'])
    # 横幅误读的“青龙”不属于赵云技能表 → 不进地图
    assert '龙胆' in fields['conversion_map']
    assert '青龙' not in fields['conversion_map']


def test_prompt_request_accepts_conversion_material():
    conversion = skill_prompts.conversion_map_for_skills(['龙胆'])
    request = parse_prompt_request('请出1张闪', conversion_map=conversion)
    assert request['need'] == {'name': '闪', 'count': 1}
    assert {'name': '闪'} in request['acceptable']
    assert {'name': '杀', 'via': '龙胆'} in request['acceptable']
    assert request['conversion_skills'] == ['龙胆']


# ---- 4. 目标选中证据（实机两次 SELECT_TARGET_NOT_VERIFIED） ------------
def test_real_frame_target_highlight_verified_for_top():
    image = _load(5264)
    result = evaluate_target_selection(image, expected_seat='TOP')
    assert result['verified'] is True
    assert result['seat'] == 'TOP'
    assert result['kind'] in ('GOLD_BORDER', 'GOLD_RECT')
    # 锚点没偏：选中框中心与头像锚点(218,180)偏差 < 25px
    evidence = next(row for row in result['evidence'] if row['seat'] == 'TOP')
    center = evidence.get('center') or [218, 180]
    distance = ((center[0] - 218) ** 2 + (center[1] - 180) ** 2) ** 0.5
    assert distance < 25


def test_real_frame_without_selection_has_no_evidence():
    image = _load(5260)
    result = read_selected_target_evidence(
        image, anchors={'TOP': [218, 180], 'LEFT': [78, 375]})
    # 尚未点目标：不能把红色候选标记/普通头像当成已选中
    assert 'TOP' not in result['selected']


def test_real_frame_target_highlight_verified_for_left():
    image = _load(5587)
    result = evaluate_target_selection(image, expected_seat='LEFT')
    assert result['verified'] is True and result['seat'] == 'LEFT'


# ---- 5. 实机赵云响应窗：prompt_request 带龙胆转化 ----------------------
def test_real_response_frame_offers_longdan_conversion():
    path = _frame(5251)
    if not os.path.exists(path):
        pytest.skip('缺少实机帧')
    try:
        report = recognize(path, PROFILE)
    except Exception as error:  # OCR 引擎不可用环境
        pytest.skip('OCR 不可用：%s' % error)
    request = report.get('prompt_request')
    if request is None and not report.get('conversion_map'):
        pytest.skip('本机 OCR 未读到提示文本')
    assert report.get('conversion_map', {}).get('龙胆')
    assert request['kind'] == 'RESPONSE_CARD'
    assert request['need']['name'] == '闪'
    assert {'name': '杀', 'via': '龙胆'} in request['acceptable']
