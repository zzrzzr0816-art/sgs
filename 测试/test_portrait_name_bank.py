"""名牌模板库扩充：写入/覆盖/回读。"""
import numpy as np

from sgs_core.vision.portrait_names import (append_template,
                                            match_portrait_texts)


def test_append_and_overwrite_template(tmp_path):
    path = tmp_path / 'strips.npz'
    first = np.full((30, 16), 120, np.uint8)
    count = append_template('测试将', first, path=path)
    assert count == 1
    second = np.full((32, 18), 200, np.uint8)
    count = append_template('测试将', second, path=path)
    assert count == 1
    with np.load(path, allow_pickle=False) as data:
        assert tuple(data['测试将'].shape) == (32, 18)
        assert int(data['测试将'][0, 0]) == 200


def test_empty_strip_rejected(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        append_template('x', None, path=tmp_path / 's.npz')

def test_match_portrait_texts_unique_name():
    assert match_portrait_texts([('曹操', 0.51)]) == ('曹操', 0.51)


def test_match_portrait_texts_ignores_ui_words():
    assert match_portrait_texts([('电脑', 0.6), ('目标', 0.6)])[0] is None


def test_match_portrait_texts_ambiguous_returns_none():
    assert match_portrait_texts([('关羽', 0.5), ('界关羽', 0.5)])[0] is None
