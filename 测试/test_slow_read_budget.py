"""慢速读屏缓存 `ScreenWorker._slow_read` 的行为测试（不加载模板、不开窗口）。

两条契约：
1. 间隔未到 → 不刷新，返回上一次的值；
2. 间隔已到 → 刷新；打开 ``SGS_SLOW_READ_BUDGET=1`` 时**每帧最多刷新一个**，
   其余继续用旧值（绝不返回未读到的数据）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.app import worker as worker_module  # noqa: E402
from sgs_core.app.worker import ScreenWorker  # noqa: E402


def _bare_worker():
    """绕过 __init__：只测 _slow_read 的缓存/预算逻辑。"""
    instance = object.__new__(ScreenWorker)
    instance._slow_cache = {}
    instance.frame_number = 1
    return instance


@pytest.fixture()
def no_budget(monkeypatch):
    monkeypatch.setattr(worker_module, 'SLOW_READ_BUDGET', False)


def test_returns_cached_value_before_interval(no_budget):
    subject = _bare_worker()
    calls = []
    subject._slow_read('k', 1.0, lambda: calls.append(1) or 'v1', now=100.0)
    value = subject._slow_read('k', 1.0, lambda: calls.append(1) or 'v2', now=100.5)
    assert value == 'v1'
    assert len(calls) == 1


def test_refreshes_after_interval(no_budget):
    subject = _bare_worker()
    calls = []
    subject._slow_read('k', 1.0, lambda: calls.append(1) or 'v1', now=100.0)
    value = subject._slow_read('k', 1.0, lambda: calls.append(1) or 'v2', now=101.5)
    assert value == 'v2'
    assert len(calls) == 2


def test_budget_limits_to_one_refresh_per_frame(monkeypatch):
    monkeypatch.setattr(worker_module, 'SLOW_READ_BUDGET', True)
    subject = _bare_worker()
    calls = {'a': 0, 'b': 0}

    def read_a():
        calls['a'] += 1
        return 'a1'

    def read_b():
        calls['b'] += 1
        return 'b1'

    assert subject._slow_read('a', 0.0, read_a, now=100.0) == 'a1'
    assert subject._slow_read('b', 0.0, read_b, now=100.0) == 'b1'
    # 同一帧内已经有 a、b 各刷新过一次预算占位，第三次只能拿到旧值
    assert subject._slow_read('a', 0.0, read_a, now=100.0) == 'a1'
    assert calls['a'] == 1
    # 下一帧才允许再次刷新
    subject.frame_number = 2
    assert subject._slow_read('b', 0.0, read_b, now=100.1) == 'b1'
    assert calls['b'] == 2


def test_none_result_is_cached_and_respected(no_budget):
    """读到 None 也是结果：必须缓存，否则慢读会每帧重跑（真实 bug）。"""
    subject = _bare_worker()
    calls = []

    def read_none():
        calls.append(1)
        return None

    first = subject._slow_read('k', 1.0, read_none, now=100.0)
    second = subject._slow_read('k', 1.0, read_none, now=100.5)
    assert first is None and second is None
    assert len(calls) == 1


def test_budget_also_applies_to_cached_none(monkeypatch):
    monkeypatch.setattr(worker_module, 'SLOW_READ_BUDGET', True)
    subject = _bare_worker()
    calls = []

    def read_none():
        calls.append(1)
        return None

    assert subject._slow_read('k', 0.0, read_none, now=100.0) is None
    assert subject._slow_read('k', 0.0, read_none, now=100.1) is None
    assert len(calls) == 1


def test_budget_never_invents_a_value(monkeypatch):
    """没有旧值可用时必须真的执行，不能返回 None 冒充结果。"""
    monkeypatch.setattr(worker_module, 'SLOW_READ_BUDGET', True)
    subject = _bare_worker()
    calls = []

    def read_value():
        calls.append(1)
        return 'first'

    assert subject._slow_read('k', 5.0, read_value, now=100.0) == 'first'
    assert len(calls) == 1
