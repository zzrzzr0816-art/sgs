"""指向线 / 目标高亮检测（真实帧裁剪 + 合成箭头）。"""
from pathlib import Path

import numpy as np

from 屏幕桥接.target_line import read_target_lines, read_target_signals

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / '对局记录/实机识屏_20261128_005549/frames'


def _canvas():
    image = np.full((788, 431, 3), 30, np.uint8)
    return image


def _draw_line(image, start, end, color, thickness=2):
    import cv2
    cv2.line(image, tuple(start), tuple(end), color, thickness)


def test_synthetic_arrow_line_from_card_to_portrait():
    image = _canvas()
    _draw_line(image, (214, 420), (78, 375), (40, 40, 210), 2)
    lines = read_target_lines(image, include_rings=False)
    assert lines, '合成指向线必须被检出'
    best = lines[0]
    assert best['kind'] == 'LINE'
    assert best['confidence'] > 0.4
    ends = {tuple(best['from']), tuple(best['to'])}
    assert any(abs(x - 78) <= 18 and abs(y - 375) <= 18 for x, y in ends)


def test_gold_line_variant_is_detected():
    image = _canvas()
    _draw_line(image, (214, 420), (360, 375), (90, 190, 235), 2)
    lines = read_target_lines(image, include_rings=False)
    assert any(line['kind'] == 'LINE' for line in lines)


def test_gold_ui_bar_in_text_band_is_not_a_target_line():
    image = _canvas()
    _draw_line(image, (60, 470), (370, 470), (90, 190, 235), 3)
    assert not read_target_lines(image, include_rings=False)


def test_blank_frame_has_no_signals():
    assert read_target_signals(_canvas())['lines'] == []
    assert read_target_signals(_canvas())['rings'] == []


def test_portrait_ring_is_reported_with_seat():
    image = _canvas()
    image[280:480, 0:7] = (230, 200, 60)
    image[280:480, 133:140] = (230, 200, 60)
    image[280:287, 0:140] = (230, 200, 60)
    image[473:480, 0:140] = (230, 200, 60)
    signals = read_target_signals(image)
    seats = {ring['seat'] for ring in signals['rings']}
    assert 'LEFT' in seats


def test_real_frame_lines_do_not_crash_and_stay_bounded():
    import cv2
    from PIL import Image

    path = REAL / 'frame-001400.png'
    if not path.exists():
        import pytest
        pytest.skip('真实帧样本缺失')
    image = np.array(Image.open(path).convert('RGB'))[:, :, ::-1]
    lines = read_target_lines(image)
    assert isinstance(lines, list)
    assert len(lines) <= 8
    for line in lines:
        assert line['kind'] in ('LINE', 'RING')
        if line['kind'] == 'LINE':
            assert isinstance(line['from'], list) and isinstance(line['to'], list)
            assert 0 <= line['from'][0] < 431 and 0 <= line['from'][1] < 788
