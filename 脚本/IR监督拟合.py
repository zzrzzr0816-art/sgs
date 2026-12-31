# -*- coding: utf-8 -*-
"""IR 监督拟合：按“效果 × 触发”建特征，拟合 109 个胜率档位。"""
import sys
from collections import Counter, defaultdict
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
EFFECT_TYPES = ['damage', 'hp_loss', 'draw', 'heal', 'discard', 'steal', 'control',
                'mark', 'phase', 'seat_swap', 'judge', 'resource', 'multi_target',
                'protect', 'defense', 'conversion', 'recast', 'move_card',
                'gain_card', 'top_control', 'damage_bonus', 'distance', 'utility']
TRIGGERS = list(PROB)


def features(gid):
    row = load_ir()[gid]
    values = defaultdict(float)
    counts = Counter()
    costs = 0.0
    for skill in row['skills']:
        triggers = skill.get('trigger') or ['active']
        trigger = triggers[0] if triggers else 'active'
        prob = max([PROB.get(t, .5) for t in triggers] or [.5])
        freq = FREQ.get(skill.get('frequency'), .7)
        for effect in skill.get('effects') or []:
            kind = effect.get('type')
            amount = effect.get('amount', 1)
            values[f'effect:{kind}'] += amount * prob * freq
            values[f'pair:{kind}__{trigger}'] += amount * prob * freq
        for item in skill.get('cost') or []:
            costs += item.get('amount', 1)
        counts[trigger] += 1
    values['cost'] = costs
    values['hp'] = row.get('hp', 4)
    values['skill_count'] = len(row['skills'])
    return values


def build():
    ir = load_ir()
    ids = list(ir)
    rows = [features(gid) for gid in ids]
    names = sorted({key for row in rows for key in row})
    X = np.array([[row.get(name, 0.0) for name in names] for row in rows])
    return ids, names, X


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
    ids, names, X = build()
    mean, std = X.mean(0), X.std(0) + 1e-9
    Xs = (X - mean) / std
    label_ids = [gid for gid in ids if gid in seen]
    y = np.array([RANK[seen[gid]] for gid in label_ids], dtype=float)
    idx = [ids.index(gid) for gid in label_ids]
    Xl = Xs[idx]
    print('generals', len(ids), 'features', len(names), 'labels', len(label_ids))
    best = None
    for alpha in (0.5, 1, 3, 10, 30, 100, 300):
        w = ridge_fit(Xl, y, alpha)
        pred = predict(w, Xl)
        train_rho = S._spearman(list(zip(pred, y)))
        folds = []
        rng = np.random.default_rng(42)
        order = rng.permutation(len(y))
        for k in range(5):
            test = order[k::5]
            train = np.array([i for i in range(len(y)) if i not in set(test.tolist())])
            w2 = ridge_fit(Xl[train], y[train], alpha)
            folds.append(S._spearman(list(zip(predict(w2, Xl[test]), y[test]))))
        cv = float(np.mean(folds))
        print('alpha', alpha, 'train', round(train_rho, 3), 'cv', round(cv, 3))
        if best is None or cv > best[0]:
            best = (cv, alpha, w, train_rho)
    print('best', best[0], 'alpha', best[1], 'train', round(best[3], 3))
    w = best[2]
    top = sorted(zip(names, w[1:]), key=lambda item: -abs(item[1]))[:30]
    print('weights', [(name, round(float(value), 2)) for name, value in top])


if __name__ == '__main__':
    main()
