# -*- coding: utf-8 -*-
"""评估选将评分对主流胜率梯队的拟合程度。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

TIERS = ['70', '60', '55', '50', '45', 'GG']


def tier_rank(tier):
    return {'70': 6, '60': 5, '55': 4, '50': 3, '45': 2, 'GG': 1}[tier]


def evaluate():
    anchors = S.load_anchors()
    rows = []
    seen = set()
    for tier in TIERS:
        for gid in anchors['tiers'].get(tier, []):
            if gid not in seen:
                seen.add(gid)
                rows.append((gid, tier))
    scores = {gid: S.overall_score(gid) for gid, _ in rows}
    # 用各档均分的中点作为阈值，把预测分映射到档位
    means = {}
    for tier in TIERS:
        ids = anchors['tiers'].get(tier, [])
        if ids:
            means[tier] = sum(scores[g] for g in ids) / len(ids)
    ordered = sorted(means, key=lambda t: means[t], reverse=True)
    # 阈值取相邻档均分中点
    boundaries = []
    for left, right in zip(ordered, ordered[1:]):
        boundaries.append((means[left] + means[right]) / 2)
    predicted = {}
    for gid, _ in rows:
        value = scores[gid]
        tier = ordered[-1]
        for index, boundary in enumerate(boundaries):
            if value >= boundary:
                tier = ordered[index]
                break
        predicted[gid] = tier
    exact = sum(1 for gid, tier in rows if predicted[gid] == tier)
    adjacent = 0
    for gid, tier in rows:
        actual = tier_rank(tier)
        guess = tier_rank(predicted[gid])
        if abs(actual - guess) <= 1:
            adjacent += 1
    pairs = [(scores[g], tier_rank(t)) for g, t in rows]
    rho = S._spearman(pairs)
    # pairwise concordance
    correct = total = 0
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if rows[i][1] == rows[j][1]:
                continue
            total += 1
            if (scores[rows[i][0]] - scores[rows[j][0]]) * (tier_rank(rows[i][1]) - tier_rank(rows[j][1])) > 0:
                correct += 1
    return {'n': len(rows), 'spearman': round(rho, 4),
            'exact': exact, 'exact_rate': round(exact / len(rows), 3),
            'adjacent': adjacent, 'adjacent_rate': round(adjacent / len(rows), 3),
            'pairwise': round(correct / max(1, total), 3),
            'means': {k: round(v, 2) for k, v in means.items()}}


if __name__ == '__main__':
    print(evaluate())
