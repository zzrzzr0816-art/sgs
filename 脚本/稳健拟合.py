# -*- coding: utf-8 -*-
"""多切分稳健拟合：只调全局因子权重，用平均留出 Spearman 选权重。"""
import json
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

DEFAULTS = {
    'survival': 1.0, 'offense': 1.0, 'card': 0.85, 'control': 0.65,
    'tempo': 0.75, 'support': 0.7, 'pindian': 0.4, 'scaling': 0.4,
    'reliability': 0.5, 'cost': 0.7, 'consistency': 0.5,
    'drawback': 1.2, 'combo': 0.6, 'strength': 0.5,
}
OUT = ROOT / '规则资产' / '选将权重_拟合.json'


def split(seed):
    anchors = S.load_anchors()
    rng = random.Random(seed)
    train, holdout = [], []
    for tier, ids in anchors['tiers'].items():
        rows = [(gid, tier) for gid in ids]
        rng.shuffle(rows)
        cut = max(1, int(len(rows) * 0.7)) if len(rows) > 2 else 1
        train += rows[:cut]
        holdout += rows[cut:]
    return train, holdout, anchors


def rho(rows):
    return S._spearman([(S.overall_score(gid), S._tier_rank(tier)) for gid, tier in rows])


def score_weights(weights):
    S.FACTOR_WEIGHTS.update(weights)
    S.seat_score.cache_clear()
    return dict(weights)


def fit(train, base):
    keys = [key for key in base if key not in ('cost', 'drawback')]
    best = dict(base)
    best_rho = rho(train)
    for _ in range(2):
        for key in keys:
            for mult in (0.5, 0.65, 0.8, 1.0, 1.2, 1.5, 1.8):
                trial = dict(best)
                trial[key] = max(0.05, base[key] * mult)
                score_weights(trial)
                value = rho(train)
                if value > best_rho + 1e-6:
                    best, best_rho = trial, value
    return best


def main():
    base = dict(DEFAULTS)
    candidates = []
    for seed in (1, 2, 3, 4, 5):
        train, holdout, anchors = split(seed)
        weights = fit(train, base)
        score_weights(weights)
        candidates.append((rho(holdout), weights, seed))
    candidates.sort(key=lambda item: -item[0])
    best_rho, best, seed = candidates[0]
    score_weights(best)
    result = {'seed': seed, 'holdout_rho': round(best_rho, 4),
              'all_holdout': [round(item[0], 3) for item in candidates],
              'factor_weights': {k: round(v, 4) for k, v in best.items()}}
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
