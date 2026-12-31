# -*- coding: utf-8 -*-
"""诊断：用通用因子做岭回归排序，看看线性模型的上限。"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

anchors = S.load_anchors()
rows = [(g, t) for t, ids in anchors['tiers'].items() for g in ids]
keys = [k for k in S.FACTOR_WEIGHTS if k not in ('cost', 'drawback')]
keys += ['strength', 'assist_burst', 'mission', 'lethal_pressure']

X, y = [], []
for gid, tier in rows:
    f = S.score_factors(S.profile(gid))
    X.append([f.get(k, 0.0) for k in keys])
    y.append(S._tier_rank(tier))
X = np.asarray(X, dtype=float)
y = np.asarray(y, dtype=float)
X = (X - X.mean(0)) / (X.std(0) + 1e-9)


def ridge(Xtr, ytr, alpha):
    w = np.linalg.solve(Xtr.T @ Xtr + alpha * np.eye(Xtr.shape[1]), Xtr.T @ (ytr - ytr.mean()))
    return w, ytr.mean()


def spearman(a, b):
    return S._spearman(list(zip(a, b)))


rng = np.random.RandomState(7)
for alpha in (0.1, 1.0, 10.0, 100.0):
    scores = []
    for _ in range(5):
        idx = rng.permutation(len(rows))
        cut = int(len(rows) * 0.7)
        tr, te = idx[:cut], idx[cut:]
        w, b = ridge(X[tr], y[tr], alpha)
        pred = X[te] @ w + b
        scores.append(spearman(pred, y[te]))
    print('alpha', alpha, 'cv_spearman', round(float(np.mean(scores)), 3),
          'folds', [round(float(v), 2) for v in scores])
