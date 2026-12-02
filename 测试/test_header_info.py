"""顶部信息条：牌堆余量识别（RapidOCR 金色数字）。"""
from sgs_core.vision.header_info import _parse_deck_tokens, read_deck_count


def _row(text, x=0.0, y=0.0):
    return {'text': text, 'center': (x, y)}


def test_deck_number_on_second_line_is_chosen():
    rows = [_row('21064900028', 100, 46),
            _row('第7轮03:18', 120, 66),
            _row('目标', 350, 72),
            _row('96', 200, 123)]
    assert _parse_deck_tokens(rows) == 96


def test_round_and_timer_texts_are_ignored():
    rows = [_row('第4轮05:08', 120, 66), _row('目标', 300, 72)]
    assert _parse_deck_tokens(rows) is None


def test_out_of_range_rejected():
    assert _parse_deck_tokens([_row('9999', 10, 100)]) is None


def test_blank_returns_none():
    assert _parse_deck_tokens([]) is None


def test_read_deck_count_blank_image_is_none():
    import numpy as np
    image = np.zeros((788, 431, 3), np.uint8)
    assert read_deck_count(image, cache_seconds=0) in (None, 0)
