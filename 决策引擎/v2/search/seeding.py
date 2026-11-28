"""W14 随机种子。

搜索中的全部随机性都从根种子派生：同一 `(seed, iteration, tag)` 得到同一条
随机序列，因此同一局面重复搜索可复现；不同迭代之间互相独立。

禁止使用 `random` 全局状态与 `hash()`（见 `core.rng`）。
"""
from __future__ import annotations

from typing import Iterable

from ..core.rng import make_rng


def iteration_rng(seed: int, iteration: int, tag: str = 'iteration'):
    """第 `iteration` 次模拟的随机源。"""
    return make_rng(seed, 'ismcts', tag, int(iteration))


def shuffled(seed: int, iteration: int, values: Iterable, tag: str = 'order') -> list:
    """确定性洗牌；返回新列表，不修改入参。"""
    items = list(values)
    iteration_rng(seed, iteration, tag).shuffle(items)
    return items


def particle_order(seed: int, iteration: int, particle_ids: Iterable) -> list:
    """粒子采样顺序；保证每个粒子恰好出现一次。"""
    return shuffled(seed, iteration, list(particle_ids), tag='particle')
