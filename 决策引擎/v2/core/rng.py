"""确定性随机源。

算法内所有随机性都必须从显式种子派生，禁止使用 `random` 模块的全局状态，
禁止依赖 `hash()`（Python 字符串哈希带进程随机盐）。
"""
from __future__ import annotations

import random

MASK32 = 0xFFFFFFFF
MASK31 = 0x7FFFFFFF
_FNV_OFFSET = 2166136261
_FNV_PRIME = 16777619


def derive_seed(*parts) -> int:
    """把任意整数/字符串组合稳定地折叠为 31 位非负种子。"""
    digest = _FNV_OFFSET
    for part in parts:
        for byte in str(part).encode('utf-8'):
            digest = ((digest ^ byte) * _FNV_PRIME) & MASK32
        digest = ((digest ^ 0xFF) * _FNV_PRIME) & MASK32
    return digest & MASK31


def make_rng(seed: int, *parts) -> random.Random:
    return random.Random(derive_seed(seed, *parts))


def particle_seed(seed: int, index: int, generation: int = 0) -> int:
    return derive_seed(seed, 'particle', int(index), int(generation))


def zone_sort_key(key) -> tuple[str, ...]:
    """zone 键排序；None 与非字符串统一转字符串，保证跨进程稳定。"""
    return tuple('' if part is None else str(part) for part in key)
