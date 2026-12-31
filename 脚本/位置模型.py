# -*- coding: utf-8 -*-
"""按位置系数变换 IR 特征，再拟合 109 档位，输出四位置评分。"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '脚本'))

import 决策引擎.选将评分器 as S  # noqa: E402
from IR监督拟合 import build, ridge_fit, predict, TIERS, RANK  # noqa: E402
from 决策引擎.位置评分_IR import POSITION  # noqa: E402
from 决策引擎.角色 import classify  # noqa: E402
import 决策引擎.位置评分_IR as RAW  # noqa: E402

OUT = ROOT / '输出报告' / 'IR位置预测_353.csv'
WEIGHTS_FILE = ROOT / '输出报告' / 'IR位置权重.json'
TIER_RANK = RANK


def transform(names, X, seat):
    coeff = POSITION[seat]
    out = X.copy()
    for j, name in enumerate(names):
        if name.startswith('effect:'):
            kind = name.split(':', 1)[1]
            out[:, j] *= coeff.get(kind, 1.0)
        elif name.startswith('pair:'):
            body = name.split(':', 1)[1]
            kind, trigger = body.split('__', 1)
            out[:, j] *= coeff.get(kind, 1.0) * coeff.get(trigger, 1.0)
    return out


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
    results = {}
    weights_out = {'names': names, 'mean': mean.tolist(), 'std': std.tolist(), 'weights': {}}
    rows = []
    for seat in ('P1', 'P2', 'P3', 'P4'):
        Xp = transform(names, Xs, seat)
        w = ridge_fit(Xp[idx], y, 100.0)
        pred = predict(w, Xp)
        results[seat] = pred
        weights_out['weights'][seat] = w.tolist()
        pairs = [(pred[i], y[k]) for k, i in enumerate(idx)]
        rho = S._spearman(pairs)
        print(seat, 'train rho', round(rho, 3))
    # 未上榜将没有监督标签，改用 IR 原始分按分位数映射，避免被回归外推压到底部
    raw = {gid: RAW.all_scores(gid) for gid in ids}
    raw_rank = {}
    for seat in ('P1', 'P2', 'P3', 'P4'):
        order = sorted(ids, key=lambda gid: raw[gid][seat])
        raw_rank[seat] = {gid: (index + 1) / len(order) for index, gid in enumerate(order)}
    for i, gid in enumerate(ids):
        if gid in seen:
            continue
        for seat in ('P1', 'P2', 'P3', 'P4'):
            results[seat][i] = 1.5 + 2.5 * raw_rank[seat][gid]
    # 以总体平均分排序，同时保留四位置
    for i, gid in enumerate(ids):
        role = classify(gid)
        rows.append({'id': gid, 'name': S.POOL[gid]['name'], 'role': role['role'],
                     **{seat: round(float(results[seat][i]), 3) for seat in results},
                     'avg': round(float(np.mean([results[seat][i] for seat in results])), 3),
                     'actual_tier': seen.get(gid, '')})
    rows.sort(key=lambda item: -item['avg'])
    with OUT.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=['id', 'name', 'role', 'P1', 'P2', 'P3', 'P4', 'avg', 'actual_tier'])
        writer.writeheader()
        writer.writerows(rows)
    WEIGHTS_FILE.write_text(json.dumps(weights_out, ensure_ascii=False), encoding='utf-8')
    print('out', OUT)
    print('weights', WEIGHTS_FILE)
    print('top10')
    for row in rows[:10]:
        print(row['name'], row['P1'], row['P2'], row['P3'], row['P4'], row['actual_tier'])


if __name__ == '__main__':
    main()
