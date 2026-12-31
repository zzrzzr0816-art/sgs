# -*- coding: utf-8 -*-
"""训练 IR 监督模型，输出全将池评分与档位。"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '脚本'))

import 决策引擎.选将评分器 as S  # noqa: E402
from IR监督拟合 import build, ridge_fit, predict, TIERS, RANK  # noqa: E402

MODEL_FILE = ROOT / '输出报告' / 'IR拟合权重.json'
PRED_FILE = ROOT / '输出报告' / 'IR预测_353.csv'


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
    w = ridge_fit(Xs[idx], y, 100.0)
    pred = predict(w, Xs)
    MODEL_FILE.write_text(json.dumps({
        'alpha': 100.0, 'names': names, 'mean': mean.tolist(),
        'std': std.tolist(), 'weights': w.tolist(),
    }, ensure_ascii=False), encoding='utf-8')
    # 按预测分排序
    order = np.argsort(-pred)
    lines = ['name,score,predicted_tier,actual_tier']
    for rank, i in enumerate(order, 1):
        gid = ids[i]
        value = float(pred[i])
        tier = ('70' if value >= 5.5 else '60' if value >= 4.5 else
                '55' if value >= 3.5 else '50' if value >= 2.5 else
                '45' if value >= 1.5 else 'GG')
        lines.append(f'{S.POOL[gid]["name"]},{value:.3f},{tier},{seen.get(gid, "")}')
    PRED_FILE.write_text('\n'.join(lines), encoding='utf-8')
    print('model', MODEL_FILE)
    print('predictions', PRED_FILE)
    print('top20')
    for rank, i in enumerate(order[:20], 1):
        print(rank, S.POOL[ids[i]]['name'], round(float(pred[i]), 2), seen.get(ids[i], '-'))


if __name__ == '__main__':
    main()
