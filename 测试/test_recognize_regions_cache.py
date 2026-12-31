"""`local_ocr.recognize_regions` 区域 OCR 缓存的行为测试。

缓存契约与 seat_labels 一致：同像素 → 同结果；调用方改坏返回值不污染缓存；
清空缓存后重算结果仍然一致。没有可用的本机 OCR 引擎时自动跳过（避免触发
PowerShell 兜底把测试拖到秒级）。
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

from sgs_core.vision import local_ocr  # noqa: E402

FRAME_CANDIDATES = [
    ROOT / '对局记录' / '实机识屏_20261202_211933' / 'frames',
    ROOT / '对局记录' / '实机识屏_20261202_200143' / 'frames',
    ROOT / '对局记录' / '实机识屏_20261128_175922' / 'frames',
]
REGIONS = {'probe': {'rect': [88, 536, 368, 600]}}


def _first_frame():
    for directory in FRAME_CANDIDATES:
        if not directory.exists():
            continue
        files = sorted(directory.glob('*.png'))
        if not files:
            continue
        data = np.frombuffer(files[-1].read_bytes(), np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if image is not None:
            return image
    return None


@pytest.fixture(scope='module')
def image():
    frame = _first_frame()
    if frame is None:
        pytest.skip('没有可用的实机录制帧')
    if local_ocr._engine() is None:
        pytest.skip('本机没有可用的 Windows OCR 引擎')
    return frame


@pytest.fixture(autouse=True)
def _clear():
    local_ocr.clear_cache()
    yield
    local_ocr.clear_cache()


def test_repeated_call_returns_same_text(image):
    first = local_ocr.recognize_regions(image, REGIONS)
    second = local_ocr.recognize_regions(image, REGIONS)
    assert isinstance(first, dict)
    assert set(first) == set(REGIONS)
    assert first['probe']['compact_text'] == second['probe']['compact_text']


def test_cache_does_not_leak_caller_mutation(image):
    first = local_ocr.recognize_regions(image, REGIONS)
    first['probe']['compact_text'] = '被调用方改坏'
    first['probe'].setdefault('lines', []).append({'text': '污染', 'words': []})
    second = local_ocr.recognize_regions(image, REGIONS)
    assert second['probe']['compact_text'] != '被调用方改坏'
    assert all(line.get('text') != '污染' for line in second['probe'].get('lines') or ())


def test_clear_cache_recomputes_same_result(image):
    first = local_ocr.recognize_regions(image, REGIONS)
    local_ocr.clear_cache()
    again = local_ocr.recognize_regions(image, REGIONS)
    assert first['probe']['compact_text'] == again['probe']['compact_text']


def test_cache_key_follows_pixels(image):
    local_ocr.recognize_regions(image, REGIONS)
    size = len(local_ocr._RESULT_CACHE)
    altered = image.copy()
    altered[536:600, 88:368] = 255
    local_ocr.recognize_regions(altered, REGIONS)
    assert len(local_ocr._RESULT_CACHE) == size + 1
