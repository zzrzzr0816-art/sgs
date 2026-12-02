"""时序（差分）指向线检测：瞬态线保留、静止 UI 直边剔除。"""
import numpy as np

from sgs_core.vision.target_line_temporal import TemporalTargetLineDetector


def _base_frame():
    """模拟战斗界面：蓝灰底 + 四角头像块 + 中央卡牌区。"""
    image = np.zeros((788, 431, 3), np.uint8)
    image[:, :] = (120, 95, 70)
    image[380:520, 150:280] = (140, 115, 90)
    for y1, x1, y2, x2 in ((70, 150, 285, 285), (280, 0, 480, 140),
                           (280, 295, 480, 431), (555, 295, 788, 431)):
        image[y1:y2, x1:x2] = (165, 140, 115)
    return image


def _warm(detector, frames=8):
    for _ in range(frames):
        detector.detect(_base_frame())


def test_transient_line_detected_after_warmup():
    import cv2
    detector = TemporalTargetLineDetector(warmup=4)
    _warm(detector, 6)
    frame = _base_frame()
    cv2.line(frame, (214, 430), (78, 375), (40, 40, 220), 2)
    lines = detector.detect(frame)
    assert lines, '瞬态指向线必须被检出'
    assert lines[0]['kind'] == 'LINE' and lines[0]['temporal'] is True
    ends = {tuple(lines[0]['from']), tuple(lines[0]['to'])}
    assert any(abs(x - 78) <= 20 and abs(y - 375) <= 20 for x, y in ends)


def test_static_ui_edges_are_not_reported():
    import cv2
    detector = TemporalTargetLineDetector(warmup=4)
    # 静态 UI 直边从一开始就存在（暖机阶段已进入背景）
    frames = []
    for _ in range(8):
        frame = _base_frame()
        cv2.line(frame, (204, 111), (232, 338), (200, 200, 200), 2)
        frames.append(frame)
    for frame in frames:
        detector.detect(frame)
    assert detector.detect(frames[-1]) == [], '静止 UI 直边不应算指向线'


def test_scene_change_resets_without_crash():
    import cv2
    detector = TemporalTargetLineDetector(warmup=3)
    _warm(detector, 5)
    scene = np.full((788, 431, 3), 240, np.uint8)
    assert detector.detect(scene) == []
    frame = np.full((788, 431, 3), 240, np.uint8)
    cv2.line(frame, (214, 430), (78, 375), (10, 10, 10), 2)
    assert isinstance(detector.detect(frame), list)


def test_blank_and_invalid_frames_are_safe():
    detector = TemporalTargetLineDetector()
    assert detector.detect(None) == []
    assert detector.detect(np.zeros((10, 10), np.uint8)) == []

def test_portrait_highlight_ring_is_not_a_target_line():
    import cv2
    detector = TemporalTargetLineDetector(warmup=4)
    _warm(detector, 6)
    frame = _base_frame()
    # 头像选中/高亮环（绿色矩形边框，位于头像框内侧）
    x1, y1, x2, y2 = 160, 80, 275, 275
    cv2.rectangle(frame, (x1, y1), (x2, y2), (60, 200, 60), 3)
    assert detector.detect(frame) == [], '目标环不能被当成指向线'
