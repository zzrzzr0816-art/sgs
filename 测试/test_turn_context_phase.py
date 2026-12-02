"""阶段横幅 OCR 文本解析（识别建立在引擎/事实之上）。"""
from sgs_core.common.turn_context import _phase_from_text


def test_all_phases_parse():
    cases = {'准备阶段': 'PREPARE', '判定阶段': 'JUDGE', '摸牌阶段': 'DRAW',
             '出牌阶段': 'PLAY', '弃牌阶段': 'DISCARD', '结束阶段': 'FINISH'}
    for text, phase in cases.items():
        assert _phase_from_text(text) == phase


def test_whitespace_and_noise_tolerated():
    assert _phase_from_text(' 出 牌 阶 段 ') == 'PLAY'
    assert _phase_from_text('无懈可击中') is None
    assert _phase_from_text('') is None


def test_phase_ocr_returns_none_for_unknown_role():
    from sgs_core.common.turn_context import _phase_from_ocr
    import numpy as np
    image = np.zeros((788, 431, 3), np.uint8)
    assert _phase_from_ocr(image, 'SELF') is None
