# -*- coding: utf-8 -*-
"""用主流胜率梯队拟合“通用因子权重”：只动全局权重，不碰单将/名单。"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

OUT = ROOT / '规则资产' / '选将权重_拟合.json'


def load_sets():
    anchors = S.load_anchors()
    listed = [gid for ids in anchors['tiers'].values() for gid in ids]
    listed_names = {S.POOL[gid].get('name') for gid in listed}
    top_names = {S.POOL[gid].get('name') for gid in anchors['tiers'].get('70', [])}
    gg_names = {S.POOL[gid].get('name') for gid in anchors['tiers'].get('GG', [])}
    rng = random.Random(20261205)
    train, holdout = [], []
    for tier, ids in anchors['tiers'].items():
        rows = [(gid, tier) for gid in ids]
        rng.shuffle(rows)
        cut = max(1, int(len(rows) * 0.7)) if len(rows) > 2 else 1
        train += rows[:cut]
        holdout += rows[cut:]
    return train, holdout, anchors, listed, listed_names, top_names, gg_names


def metrics(rows, listed, listed_names, top_names, gg_names):
    pairs = [(S.overall_score(gid), S._tier_rank(tier)) for gid, tier in rows]
    rho = S._spearman(pairs)
    ranked = sorted(listed, key=lambda gid: -S.overall_score(gid))
    top5 = [S.POOL[gid].get('name') for gid in ranked[:5]]
    bottom5 = [S.POOL[gid].get('name') for gid in ranked[-5:]]
    top_overlap = len(set(top5) & top_names)
    bottom_overlap = len(set(bottom5) & gg_names)
    means = {}
    for tier, ids in S.load_anchors()['tiers'].items():
        if ids:
            means[tier] = sum(S.overall_score(gid) for gid in ids) / len(ids)
    order = ['70', '60', '55', '50', '45', 'GG']
    inversions = sum(1 for left, right in zip(order, order[1:])
                     if left in means and right in means and means[left] < means[right])
    return {'rho': rho, 'top_overlap': top_overlap, 'bottom_overlap': bottom_overlap,
            'inversions': inversions, 'top5': top5, 'bottom5': bottom5, 'means': means}


def composite(result):
    return (result['rho'] + result['top_overlap'] * 0.25 +
            result['bottom_overlap'] * 0.15 - result['inversions'] * 0.2)


def apply_weights(weights):
    S.FACTOR_WEIGHTS.update(weights)
    S.seat_score.cache_clear()


def main():
    train, holdout, anchors, listed, listed_names, top_names, gg_names = load_sets()
    base = dict(S.FACTOR_WEIGHTS)
    keys = [key for key in base if key not in ('cost', 'drawback')]

    def evaluate(rows, weights):
        apply_weights(weights)
        return metrics(rows, listed, listed_names, top_names, gg_names)

    best = dict(base)
    best_train = evaluate(train, best)
    best_score = composite(best_train)
    for _ in range(3):
        improved = False
        for key in keys:
            for mult in (0.5, 0.65, 0.8, 1.0, 1.2, 1.5, 1.8):
                trial = dict(best)
                trial[key] = max(0.05, base[key] * mult)
                result = evaluate(train, trial)
                score = composite(result)
                if score > best_score + 1e-6:
                    best, best_train, best_score = trial, result, score
                    improved = True
        if not improved:
            break

    base_holdout = evaluate(holdout, base)
    best_holdout = evaluate(holdout, best)
    accepted = composite(best_holdout) >= composite(base_holdout) - 0.01
    final = best if accepted else base
    final_train = best_train if accepted else evaluate(train, base)
    final_holdout = best_holdout if accepted else base_holdout
    apply_weights(final)
    result = {
        'accepted': accepted,
        'train': {k: (round(v, 4) if isinstance(v, float) else v)
                  for k, v in final_train.items() if k != 'means'},
        'holdout': {k: (round(v, 4) if isinstance(v, float) else v)
                    for k, v in final_holdout.items() if k != 'means'},
        'tier_means': {k: round(v, 2) for k, v in final_train['means'].items()},
        'factor_weights': {key: round(value, 4) for key, value in final.items()},
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
