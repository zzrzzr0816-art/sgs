# -*- coding: utf-8 -*-
"""用 109 个上榜胜率做监督拟合，检验通用特征的上限。"""
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

TIERS = ['70', '60', '55', '50', '45', 'GG']
RANK = {'70': 6, '60': 5, '55': 4, '50': 3, '45': 2, 'GG': 1}


def unique_labels():
    anchors = S.load_anchors()
    seen = {}
    for tier in TIERS:
        for gid in anchors['tiers'].get(tier, []):
            seen.setdefault(gid, tier)
    return seen


def numeric_features(gid):
    data = S.profile(gid)
    factors = S.score_factors(data)
    m = data['metrics']
    values = [float(v) for v in factors.values()]
    values += [float(m[k]) for k in sorted(m)]
    values += [data['hp'], data['skills'], data['key_cards'],
               data['deck_support'], data['blood_value'], data['strategy'],
               data['lethal_pressure'], len(S.archetypes(gid))]
    return values


def char_ngrams(text, n=2):
    text = text.replace(' ', '')
    return Counter(text[i:i + n] for i in range(max(0, len(text) - n + 1)))


def build():
    labels = unique_labels()
    ids = list(S.POOL)
    docs = {gid: S.skill_text(gid) for gid in ids}
    df = Counter()
    grams = {}
    for gid, text in docs.items():
        counter = char_ngrams(text)
        grams[gid] = counter
        for gram in counter:
            df[gram] += 1
    vocab = [gram for gram, count in df.items() if count >= 2]
    index = {gram: i for i, gram in enumerate(vocab)}
    rows = []
    for gid in ids:
        numeric = numeric_features(gid)
        text = np.zeros(len(vocab))
        for gram, count in grams[gid].items():
            j = index.get(gram)
            if j is not None:
                text[j] = 1.0 + math.log(count)
        rows.append((gid, np.array(numeric), text))
    numeric = np.array([row[1] for row in rows])
    numeric = (numeric - numeric.mean(0)) / (numeric.std(0) + 1e-9)
    text = np.array([row[2] for row in rows])
    text = text / (np.linalg.norm(text, axis=1, keepdims=True) + 1e-9)
    return ids, numeric, text, labels


def ridge_fit(X, y, alpha):
    X = np.column_stack([np.ones(len(X)), X])
    reg = np.eye(X.shape[1]) * alpha
    reg[0, 0] = 0
    return np.linalg.solve(X.T @ X + reg, X.T @ y)


def predict(w, X):
    return np.column_stack([np.ones(len(X)), X]) @ w


def spearman(a, b):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    return S._spearman(list(zip(a, b))) if len(a) > 2 else 0.0


def evaluate(y_true, y_pred):
    rho = spearman(y_true, y_pred)
    exact = sum(1 for a, b in zip(y_true, y_pred) if tier_from_score(b) == a)
    adjacent = sum(1 for a, b in zip(y_true, y_pred) if abs(RANK[tier_from_score(b)] - a) <= 1)
    return rho, exact / len(y_true), adjacent / len(y_true)


def tier_from_score(score):
    if score >= 5.5:
        return '70'
    if score >= 4.5:
        return '60'
    if score >= 3.5:
        return '55'
    if score >= 2.5:
        return '50'
    if score >= 1.5:
        return '45'
    return 'GG'


def main():
    ids, numeric, text, labels = build()
    print('generals', len(ids), 'numeric', numeric.shape[1], 'text', text.shape[1], 'labels', len(labels))
    label_ids = [gid for gid in ids if gid in labels]
    y = np.array([RANK[labels[gid]] for gid in label_ids], dtype=float)
    Xn = numeric[[ids.index(g) for g in label_ids]]
    Xt = text[[ids.index(g) for g in label_ids]]
    for name, X in (('numeric', Xn), ('text', Xt), ('both', np.hstack([Xn, Xt]))):
        for alpha in (1.0, 10.0, 50.0, 200.0):
            w = ridge_fit(X, y, alpha)
            pred = predict(w, X)
            rho, exact, adjacent = evaluate(y, pred)
            # 5-fold CV
            fold_rho = []
            fold_adj = []
            rng = np.random.default_rng(42)
            order = rng.permutation(len(y))
            for fold in range(5):
                test = set(order[fold::5].tolist())
                train = [i for i in range(len(y)) if i not in test]
                test = [i for i in range(len(y)) if i in test]
                w2 = ridge_fit(X[train], y[train], alpha)
                p2 = predict(w2, X[test])
                fold_rho.append(spearman(y[test], p2))
                fold_adj.append(sum(1 for i, t in zip(test, p2)
                                    if abs(RANK[tier_from_score(t)] - RANK[labels[label_ids[i]]]) <= 1) / len(test))
            print(name, 'alpha', alpha, 'train rho', round(rho, 3),
                  'exact', round(exact, 3), 'adj', round(adjacent, 3),
                  'cv rho', round(float(np.mean(fold_rho)), 3),
                  'cv adj', round(float(np.mean(fold_adj)), 3))


if __name__ == '__main__':
    main()
