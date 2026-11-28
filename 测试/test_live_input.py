"""离线点击后端测试：坐标校验与可诊断的拒绝码（不发送任何真实输入）。"""
import os

import pytest

from 屏幕桥接.live_capture import LockedWindow
from 屏幕桥接.live_input import (ClickRefused, REASON_OCCLUDED, REASON_POINT,
                                  REASON_UNKNOWN, REASON_WINDOW, click_client,
                                  refusal_code, validate_point)


def _locked(hwnd=0):
    return LockedWindow(hwnd=hwnd, title='fixture', pid=0, process='fixture',
                        client_width=431, client_height=788, locked_at=0.0)


def test_validate_point_accepts_integer_client_pixels():
    assert validate_point((431, 788), 0, 0) == (0, 0)
    assert validate_point((431, 788), 430, 787) == (430, 787)


def test_validate_point_rejects_non_integer_with_point_code():
    with pytest.raises(ClickRefused) as caught:
        validate_point((431, 788), 1.0, 2)
    assert caught.value.code == REASON_POINT


@pytest.mark.parametrize('point', [(-1, 0), (431, 0), (0, 788), (500, 900)])
def test_validate_point_rejects_outside_client_with_point_code(point):
    with pytest.raises(ClickRefused) as caught:
        validate_point((431, 788), *point)
    assert caught.value.code == REASON_POINT


def test_click_refused_carries_code_and_keeps_operator_message():
    raised = ClickRefused(REASON_OCCLUDED, '点击位置被其他窗口遮挡')
    assert raised.code == REASON_OCCLUDED
    assert raised.message == '点击位置被其他窗口遮挡'
    assert str(raised) == '点击位置被其他窗口遮挡'
    assert raised.to_dict() == {'code': REASON_OCCLUDED,
                                'message': '点击位置被其他窗口遮挡'}
    # Backwards compatible single-argument form.
    legacy = ClickRefused('旧调用只给中文')
    assert legacy.code == REASON_UNKNOWN
    assert str(legacy) == '旧调用只给中文'


def test_refusal_code_marks_plain_exceptions_as_unknown():
    assert refusal_code(ClickRefused('SIZE', '尺寸变化')) == 'SIZE'
    assert refusal_code(ValueError('boom')) == REASON_UNKNOWN
    assert refusal_code(None) == REASON_UNKNOWN


def test_click_client_rejects_unlocked_object_without_touching_windows():
    with pytest.raises(ClickRefused) as caught:
        click_client(object(), 10, 10)
    assert caught.value.code == REASON_WINDOW


@pytest.mark.skipif(os.name != 'nt', reason='Win32 输入后端仅在 Windows 可用')
def test_click_client_rejects_dead_handle_before_sending_input():
    with pytest.raises(ClickRefused) as caught:
        click_client(_locked(hwnd=0), 10, 10)
    assert caught.value.code in (REASON_WINDOW, 'MINIMIZED', 'SIZE')
