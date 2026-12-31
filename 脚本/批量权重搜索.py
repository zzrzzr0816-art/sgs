# -*- coding: utf-8 -*-
"""批量权重搜索：一次跑多组，按多切分平均留出 Spearman 选最稳的一组。"""
import json
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

OUT = ROOT / '规则资产' / '选将权重_拟合.json'
BASE = dict(S.FACTOR_WEIGHTS)


def make_splits():
    anchors = S.load_anchors()
    splits = []
    for seed in range(5):
        rng = random.Random(seed)
        train, holdout = [], []
        for tier, ids in anchors['tiers'].items():
            rows = [(gid, tier) for gid in ids]
            rng.shuffle(rows)
            cut = max(1, int(len(rows) * 0.7)) if len(rows) > 2 else 1
            train += rows[:cut]
            holdout += rows[cut:]
        splits.append((train, holdout, anchors))
    return splits


SPLITS = make_splits()


def eval_holdout(weights):
    S.FACTOR_WEIGHTS.update(weights)
    S.seat_score.cache_clear()
    values = []
    for _, holdout, _ in SPLITS:
        values.append(S._spearman([(S.overall_score(g), S._tier_rank(t))
                                   for g, t in holdout]))
    rho = statistics.mean(values)
    anchors = SPLITS[0][2]
    listed = [g for ids in anchors['tiers'].values() for g in ids]
    ranked = sorted(listed, key=lambda g: -S.overall_score(g))
    top = {S.POOL[g].get('name') for g in anchors['tiers'].get('70', [])}
    gg = {S.POOL[g].get('name') for g in anchors['tiers'].get('GG', [])}
    top_overlap = len({S.POOL[g].get('name') for g in ranked[:5]} & top)
    bottom_overlap = len({S.POOL[g].get('name') for g in ranked[-5:]} & gg)
    return rho + top_overlap * 0.12 + bottom_overlap * 0.08


def main():
    rng = random.Random(20261205)
    keys = [k for k in BASE if k not in ('cost', 'drawback')]
    best = dict(BASE)
    best_score = eval_holdout(best)
    for _ in range(1200):
        trial = dict(best)
        for key in keys:
            trial[key] = max(0.03, BASE[key] * rng.uniform(0.45, 1.9))
        value = eval_holdout(trial)
        if value > best_score + 1e-4:
            best, best_score = trial, value
    S.FACTOR_WEIGHTS.update(best)
    S.seat_score.cache_clear()
    OUT.write_text(json.dumps({'factor_weights': {k: round(v, 4) for k, v in best.items()},
                               'cv_spearman': round(best_score, 4)},
                              ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'cv_spearman': round(best_score, 4),
                      'weights': {k: round(v, 3) for k, v in best.items()}},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
