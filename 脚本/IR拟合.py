# -*- coding: utf-8 -*-
"""用技能 IR 的聚合特征拟合 109 个胜率档位。"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402
from 决策引擎.技能IR import load_ir  # noqa: E402

TIERS = ['70', '60', '55', '50', '45', 'GG']
RANK = {'70': 6, '60': 5, '55': 4, '50': 3, '45': 2, 'GG': 1}
PROB = {'game_start': .9, 'prepare': .8, 'judge': .5, 'draw_phase': .7, 'play_phase': .9,
        'discard_phase': .7, 'end_phase': .8, 'damaged': .5, 'damage_dealt': .5,
        'use_card': .8, 'targeted': .7, 'judge_result': .5, 'dying': .2, 'death': .1,
        'phase_end': .6}
FREQ = {'limited': .25, 'mission': .5, 'awakening': .5, 'once_turn': .8,
        'once_phase': .8, 'once_round': .6, 'per_damage': .5, 'passive': .8, 'active': .7}
EFFECTS = ['damage', 'hp_loss', 'draw', 'heal', 'discard', 'steal', 'control',
           'mark', 'phase', 'seat_swap', 'judge', 'resource', 'multi_target',
           'protect', 'damage_bonus']
TRIGGERS = list(PROB)


def ir_features(gid):
    row = load_ir()[gid]
    effects = {key: 0.0 for key in EFFECTS}
    triggers = {key: 0 for key in TRIGGERS}
    costs = 0.0
    for skill in row['skills']:
        prob = max([PROB.get(t, .6) for t in skill['trigger']] or [.6])
        freq = FREQ.get(skill['frequency'], .7)
        for effect in skill['effects']:
            if effect['type'] in effects:
                effects[effect['type']] += effect['amount'] * prob * freq
        for trigger in skill['trigger']:
            if trigger in triggers:
                triggers[trigger] += 1
        costs += sum(c['amount'] for c in skill['cost'])
    values = [effects[key] for key in EFFECTS] + [float(triggers[key]) for key in TRIGGERS]
    values += [costs, row['hp'], len(row['skills'])]
    return np.array(values, dtype=float), EFFECTS + TRIGGERS + ['costs', 'hp', 'skill_count']


def ridge_fit(X, y, alpha):
    X = np.column_stack([np.ones(len(X)), X])
    reg = np.eye(X.shape[1]) * alpha
    reg[0, 0] = 0
    return np.linalg.solve(X.T @ X + reg, X.T @ y)


def predict(w, X):
    return np.column_stack([np.ones(len(X)), X]) @ w


def main():
    anchors = S.load_anchors()
    seen = {}
    for tier in TIERS:
        for gid in anchors['tiers'].get(tier, []):
            seen.setdefault(gid, tier)
    ids = list(load_ir())
    X, names = zip(*(ir_features(gid) for gid in ids))
    X = np.array(X)
    mean, std = X.mean(0), X.std(0) + 1e-9
    X = (X - mean) / std
    label_ids = [gid for gid in ids if gid in seen]
    y = np.array([RANK[seen[gid]] for gid in label_ids], dtype=float)
    Xl = X[[ids.index(gid) for gid in label_ids]]
    for alpha in (1, 10, 50, 100, 200):
        w = ridge_fit(Xl, y, alpha)
        pred = predict(w, Xl)
        rho = S._spearman(list(zip(pred, y)))
        fold = []
        rng = np.random.default_rng(42)
        order = rng.permutation(len(y))
        for k in range(5):
            test = order[k::5]
            train = np.array([i for i in range(len(y)) if i not in set(test.tolist())])
            w2 = ridge_fit(Xl[train], y[train], alpha)
            fold.append(S._spearman(list(zip(predict(w2, Xl[test]), y[test]))))
        print('alpha', alpha, 'train', round(rho, 3), 'cv', round(float(np.mean(fold)), 3))
        if alpha == 100:
            top = sorted(zip(names, w[1:]), key=lambda item: -abs(item[1]))[:15]
            print('weights', [(n, round(v, 2)) for n, v in top])


if __name__ == '__main__':
    main()
