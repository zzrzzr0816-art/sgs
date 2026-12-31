"""座位号 / 名牌条「像素摘要缓存」的语义测试（不打开窗口、不点击）。

缓存的三条契约：
1. 同像素重复读取 → 结果完全一致；
2. 调用方修改返回的 dict 不会污染缓存；
3. 像素/模板库变化 → 缓存 key 变化（不会复用旧结果）。

真实帧缺失时自动跳过，不阻塞 CI。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.vision import seat_labels  # noqa: E402

FRAME_CANDIDATES = [
    ROOT / '对局记录' / '实机识屏_20261202_211933' / 'frames',
    ROOT / '对局记录' / '实机识屏_20261202_200143' / 'frames',
    ROOT / '对局记录' / '实机识屏_20261128_175922' / 'frames',
]


def _first_frame():
    for directory in FRAME_CANDIDATES:
        if not directory.exists():
            continue
        files = sorted(directory.glob('*.png'))
        if files:
            data = np.frombuffer(files[-1].read_bytes(), np.uint8)
            image = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if image is not None:
                return image
    return None


@pytest.fixture()
def image():
    frame = _first_frame()
    if frame is None:
        pytest.skip('没有可用的实机录制帧')
    return frame


@pytest.fixture(autouse=True)
def _clear_caches():
    for name in ('_LABEL_CACHE', '_DISTANCE_CACHE', '_GENERAL_CACHE',
                 '_match_seat_cache'):
        getattr(seat_labels, name).clear()
    yield


def test_seat_labels_repeatable(image):
    first = seat_labels.read_seat_labels(image)
    second = seat_labels.read_seat_labels(image)
    assert isinstance(first, dict)
    assert first == second


def test_seat_labels_cache_survives_caller_mutation(image):
    first = seat_labels.read_seat_labels(image)
    if not first:
        pytest.skip('这一帧没有座位号区域')
    role = sorted(first)[0]
    first[role]['seat'] = 999
    third = seat_labels.read_seat_labels(image)
    assert (third.get(role) or {}).get('seat') != 999


def test_seat_labels_key_changes_when_pixels_change(image):
    if seat_labels._labels_key(image) is None:
        pytest.skip('这一帧座位号区域不完整')
    seat_labels.read_seat_labels(image)
    size = len(seat_labels._LABEL_CACHE)
    altered = image.copy()
    role = 'SELF' if 'SELF' in seat_labels.ROLES else sorted(seat_labels.ROLES)[0]
    x1, y1, x2, y2 = seat_labels._region(role)
    altered[y1:y2, x1:x2] = 0
    seat_labels.read_seat_labels(altered)
    assert len(seat_labels._LABEL_CACHE) == size + 1


def test_seat_labels_key_carries_template_count(image):
    key = seat_labels._labels_key(image)
    if key is None:
        pytest.skip('这一帧座位号区域不完整')
    assert key[0] == len(seat_labels._seat_templates())


def test_self_general_repeatable(image):
    first = seat_labels.read_self_general(image)
    second = seat_labels.read_self_general(image)
    assert isinstance(first, (dict, type(None)))
    assert first == second


def test_self_general_cache_survives_caller_mutation(image):
    first = seat_labels.read_self_general(image)
    if not isinstance(first, dict):
        pytest.skip('这一帧没有读到名牌条')
    original_name = first.get('general_name')
    first['general_name'] = '被调用方改坏'
    second = seat_labels.read_self_general(image)
    assert second.get('general_name') == original_name
