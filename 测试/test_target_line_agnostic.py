"""颜色无关的指向线检测（TopHat 细结构 + 直线布局）。"""
import numpy as np

from 屏幕桥接.target_line import read_target_signals


def _canvas():
    """模拟战斗界面：蓝灰渐变底 + 中央出牌区 + 四角头像块。"""
    image = np.zeros((788, 431, 3), np.uint8)
    image[:, :] = (120, 95, 70)  # BGR 蓝灰底
    # 中央“打出的牌”区域与四角头像区，稍微提亮，模拟真实底板。
    image[380:520, 150:280] = (140, 115, 90)
    for y1, x1, y2, x2 in ((70, 150, 285, 285), (280, 0, 480, 140),
                           (280, 295, 480, 431), (555, 295, 788, 431)):
        image[y1:y2, x1:x2] = (165, 140, 115)
    return image


def _draw(image, start, end, color, thickness=2):
    import cv2
    cv2.line(image, tuple(start), tuple(end), color, thickness)


def _assert_line_to(image, plateau, tolerance=20):
    lines = read_target_signals(image, include_rings=False)['lines']
    assert lines, '合成指向线必须被检出'
    for line in lines:
        ends = (tuple(line['from']), tuple(line['to']))
        for point in ends:
            if (abs(point[0] - plateau[0]) <= tolerance
                    and abs(point[1] - plateau[1]) <= tolerance):
                return
    raise AssertionError(f'未检到通往 {plateau} 的线：{lines}')


def test_all_common_colors_are_detected():
    """红/粉/金/青/白/绿/紫都要能检出（不能依赖色相）。"""
    colors = [
        (40, 40, 220),    # 红
        (60, 150, 240),   # 金
        (230, 200, 60),   # 青
        (235, 235, 235),  # 白
        (80, 220, 80),    # 绿
        (230, 80, 230),   # 紫
    ]
    for index, color in enumerate(colors):
        image = _canvas()
        target = (78, 375) if index % 2 == 0 else (360, 375)
        _draw(image, (214, 430), target, color, 2)
        _assert_line_to(image, target)


def test_card_to_top_portrait_color_is_detected():
    image = _canvas()
    _draw(image, (214, 420), (218, 180), (60, 150, 240), 2)
    _assert_line_to(image, (218, 180))


def test_horizontal_text_band_line_is_rejected():
    image = _canvas()
    _draw(image, (60, 470), (370, 470), (235, 235, 235), 3)
    assert not read_target_signals(image, include_rings=False)['lines']


def test_short_improper_line_is_rejected():
    image = _canvas()
    _draw(image, (214, 430), (160, 435), (40, 40, 220), 2)
    assert not read_target_signals(image, include_rings=False)['lines']


def test_blank_frame_has_no_lines():
    assert read_target_signals(_canvas(), include_rings=False)['lines'] == []
