"""顶部信息条：牌堆余量解析。"""
from sgs_core.vision.header_info import _parse_deck_tokens, read_deck_count


def _word(text, x=0.0):
    return {'text': text, 'x': x}


def test_rightmost_integer_is_deck_count():
    words = [_word('00:06', 30), _word('目标', 200), _word('142', 450)]
    assert _parse_deck_tokens(words, width=600) == 142


def test_timer_tokens_are_ignored():
    words = [_word('05:08', 30), _word('95', 450)]
    assert _parse_deck_tokens(words, width=600) == 95


def test_no_number_returns_none():
    assert _parse_deck_tokens([_word('第4轮'), _word('目标')], width=600) is None


def test_round_digit_is_not_deck_count():
    words = [_word('8', 20), _word('目标', 90)]
    assert _parse_deck_tokens(words, width=600) is None


def test_out_of_range_is_rejected():
    assert _parse_deck_tokens([_word('9999', 500)], width=600) is None


def test_read_deck_count_on_blank_image_is_none():
    import numpy as np
    image = np.zeros((788, 431, 3), np.uint8)
    assert read_deck_count(image, cache_seconds=0) in (None, 0)
