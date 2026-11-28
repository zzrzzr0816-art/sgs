"""§20 Dataset Splitter：按 match_id 切分 train/eval/test（同一场比赛不得跨分片）。

    - 切分单位是 match_id（§20 / §29-D），而非样本。
    - 以 split_seed 做确定性哈希排序 → 可复现（§21 / §29-J）。
    - 默认 80/10/10；比赛数过少时保证 eval/test 至少各 1 场。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple


@dataclass
class SplitResult:
    assignments: Dict[str, str]          # match_id → train/eval/test
    sizes: Dict[str, int]                # split → match 数
    seed: int
    ratios: Tuple[float, float, float]

    def to_dict(self) -> dict:
        return {
            "seed": self.seed,
            "ratios": list(self.ratios),
            "match_sizes": self.sizes,
            "assignments": self.assignments,
        }


def _key(seed: int, match_id: str) -> str:
    return hashlib.sha256(f"{seed}:{match_id}".encode("utf-8")).hexdigest()


def assign_splits(match_ids: Sequence[str], *, seed: int = 20261007,
                  ratios: Tuple[float, float, float] = (0.8, 0.1, 0.1)) -> SplitResult:
    uniq = sorted(set(match_ids))
    ordered = sorted(uniq, key=lambda m: _key(seed, m))
    n = len(ordered)
    assignments: Dict[str, str] = {}

    if n == 0:
        return SplitResult(assignments, {"train": 0, "eval": 0, "test": 0}, seed, ratios)

    n_train = int(n * ratios[0])
    n_eval = int(n * ratios[1])
    # 保底：n>=3 时 eval/test 各至少 1；n>=1 时 train 至少 1
    if n >= 3:
        n_train = min(n_train, n - 2)
        n_eval = max(n_eval, 1)
        if n_train + n_eval >= n:
            n_eval = n - n_train - 1
    elif n == 2:
        n_train, n_eval = 1, 1
    elif n == 1:
        n_train, n_eval = 1, 0

    for i, m in enumerate(ordered):
        if i < n_train:
            assignments[m] = "train"
        elif i < n_train + n_eval:
            assignments[m] = "eval"
        else:
            assignments[m] = "test"

    sizes = {k: sum(1 for v in assignments.values() if v == k)
             for k in ("train", "eval", "test")}
    return SplitResult(assignments, sizes, seed, ratios)
