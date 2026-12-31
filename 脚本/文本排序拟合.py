# -*- coding: utf-8 -*-
"""用文本+数值特征做排序拟合，并校准档位阈值。"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '脚本'))

import 决策引擎.选将评分器 as S  # noqa: E402
from 监督拟合 import build, ridge_fit, predict, RANK, TIERS  # noqa: E402


def best_thresholds(y, pred):
    """在预测分上找 5 个切点，最大化档位命中（允许相邻）。"""
    order = np.argsort(pred)
    values = pred[order]
    labels = y[order]
    n = len(values)
    # 动态规划：分成 6 段，按真实档位顺序 6..1
    # 简化：用真实档位均值作为初始切点，再网格搜
    cuts = []
    for rank in (5, 4, 3, 2, 1):
        candidates = values[(labels <= rank + 1) & (labels >= rank)]
        cuts.append(float(np.median(candidates)) if len(candidates) else float(np.median(values)))
    cuts = sorted(cuts, reverse=True)
    best = None
    for _ in range(3):
        for i in range(5):
            for delta in np.linspace(-0.5, 0.5, 21):
                trial = cuts.copy()
                trial[i] += delta
                trial = sorted(trial, reverse=True)
                guess = np.array([sum(1 for c in trial if p < c) for p in pred]) + 1
                exact = float(np.mean(guess == y))
                adjacent = float(np.mean(np.abs(guess - y) <= 1))
                score = adjacent + exact * 0.5
                if best is None or score > best[0]:
                    best = (score, trial, exact, adjacent)
        cuts = best[1]
    return best


def main():
    ids, numeric, text, labels = build()
    label_ids = [gid for gid in ids if gid in labels]
    y = np.array([RANK[labels[gid]] for gid in label_ids], dtype=float)
    X = np.hstack([numeric[[ids.index(g) for g in label_ids]],
                   text[[ids.index(g) for g in label_ids]]])
    # 只用文本，避免 123 维数值过拟合
    X = text[[ids.index(g) for g in label_ids]]
    w = ridge_fit(X, y, 1.0)
    pred = predict(w, X)
    best = best_thresholds(y, pred)
    print('train rho', round(S._spearman(list(zip(pred, y))), 3))
    print('exact', round(best[2], 3), 'adjacent', round(best[3], 3), 'cuts', [round(x, 2) for x in best[1]])
    # 全将池预测并输出前 60
    all_text = text
    all_pred = predict(w, all_text)
    ranked = sorted(zip(ids, all_pred), key=lambda item: -item[1])
    print('top60:')
    for gid, value in ranked[:60]:
        print(S.POOL[gid]['name'], round(float(value), 2), labels.get(gid, '-'))


if __name__ == '__main__':
    main()
