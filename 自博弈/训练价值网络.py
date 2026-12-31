# -*- coding: utf-8 -*-
"""训练价值网络 v0：局面 -> team0 胜率。

数据：输出报告/自博弈/auto_*.jsonl（自博弈采集，含逐决策样本）
目标：winner_team（1=1/4 队赢，0=2/3 队赢）
输出：模型/20261204_value_v0/{manifest.json,value.pt} + 报告
"""
from __future__ import annotations

import json
import math
import random
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from torch import nn  # noqa: E402

DATA_DIR = ROOT / '输出报告' / '自博弈'
MODEL_DIR = ROOT / '模型' / '20261204_value_v0'
PHASES = ('PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL', 'MULLIGAN',
          'SELECT_GENERAL', 'UNKNOWN', 'OTHER')
FEATURE_SPEC = {
    'version': 'v1',
    'scalars': ['round', 'deck', 'discard', 'actor_team',
                't0_hp', 't0_hand', 't0_alive', 't1_hp', 't1_hand', 't1_alive',
                'action_count', 'pending', 'explored'],
    'per_seat': ['hp', 'hand', 'alive'],
    'phases': list(PHASES),
}


def phase_of(value):
    value = str(value or '')
    if value in PHASES:
        return value
    if not value:
        return 'UNKNOWN'
    return 'OTHER'


def features(decision):
    hp = decision.get('hp') or {}
    hand = decision.get('hand') or {}
    alive = decision.get('alive') or {}
    seats = ('P1', 'P2', 'P3', 'P4')
    t0 = ('P1', 'P4')
    t1 = ('P2', 'P3')

    def total(keys, table, default=0.0):
        return float(sum(table.get(k, default) or 0 for k in keys))

    scalars = [
        min(10.0, float(decision.get('round') or 0)) / 10.0,
        min(160.0, float(decision.get('deck') or 0)) / 160.0,
        min(160.0, float(decision.get('discard') or 0)) / 160.0,
        float(decision.get('actor_team') or 0),
        total(t0, hp) / 8.0,
        total(t0, hand) / 10.0,
        total(t0, alive) / 2.0,
        total(t1, hp) / 8.0,
        total(t1, hand) / 10.0,
        total(t1, alive) / 2.0,
        min(20, float(decision.get('action_count') or sum((decision.get('action_types') or {}).values()))) / 20.0,
        1.0 if decision.get('pending') else 0.0,
        1.0 if decision.get('explored') else 0.0,
    ]
    seat_values = []
    for seat in seats:
        seat_values.extend([
            min(4.0, float(hp.get(seat) or 0)) / 4.0,
            min(10.0, float(hand.get(seat) or 0)) / 10.0,
            1.0 if alive.get(seat) else 0.0,
        ])
    phase = phase_of(decision.get('phase'))
    phase_onehot = [1.0 if phase == item else 0.0 for item in PHASES]
    return scalars + seat_values + phase_onehot


def load_dataset(data_dir=None, max_games=0):
    data_root = Path(data_dir) if data_dir else DATA_DIR
    xs = []
    ys = []
    games = 0
    for path in sorted(data_root.rglob('auto_*.jsonl')):
        for line in path.read_text(encoding='utf-8', errors='ignore').split('\n'):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            winner = row.get('winner_team')
            decisions = row.get('decisions') or []
            if winner not in (0, 1) or not decisions:
                continue
            games += 1
            label = 1.0 if winner == 0 else 0.0
            for decision in decisions:
                xs.append(features(decision))
                ys.append(label)
            if max_games and games >= max_games:
                break
        if max_games and games >= max_games:
            break
    X = np.asarray(xs, dtype=np.float32)
    y = np.asarray(ys, dtype=np.float32).reshape(-1, 1)
    return X, y, games


def auc_score(y_true, scores):
    order = np.argsort(scores)
    ranks = np.empty(len(scores), dtype=np.float64)
    ranks[order] = np.arange(1, len(scores) + 1)
    pos = y_true == 1
    n_pos = int(pos.sum())
    n_neg = len(y_true) - n_pos
    if n_pos == 0 or n_neg == 0:
        return 0.5
    sum_pos = ranks[pos].sum()
    return float((sum_pos - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


class ValueNet(nn.Module):
    def __init__(self, in_dim):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 128), nn.ReLU(),
            nn.Linear(128, 64), nn.ReLU(),
            nn.Linear(64, 1),
        )

    def forward(self, x):
        return self.net(x)


def evaluate(model, X, y):
    model.eval()
    with torch.no_grad():
        logits = model(torch.from_numpy(X)).numpy().reshape(-1)
    probs = 1.0 / (1.0 + np.exp(-logits))
    pred = (probs >= 0.5).astype(np.float32)
    labels = y.reshape(-1)
    acc = float((pred == labels).mean())
    ll = float(-np.mean(labels * np.log(np.clip(probs, 1e-6, 1)) +
                        (1 - labels) * np.log(np.clip(1 - probs, 1e-6, 1))))
    brier = float(np.mean((probs - labels) ** 2))
    return {'accuracy': round(acc, 4), 'logloss': round(ll, 4),
            'brier': round(brier, 4), 'auc': round(auc_score(labels, probs), 4),
            'samples': int(len(labels))}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--data-dir', type=str, default=str(DATA_DIR))
    ap.add_argument('--init', type=str, default='', help='从上一阶段模型热启动（目录内 value.pt）')
    ap.add_argument('--out-dir', type=str, default=str(MODEL_DIR))
    ap.add_argument('--report', type=str, default='')
    ap.add_argument('--epochs', type=int, default=12)
    ap.add_argument('--max-games', type=int, default=0)
    ap.add_argument('--min-samples', type=int, default=1000)
    args = ap.parse_args()

    started = time.time()
    model_dir = Path(args.out_dir)
    X, y, games = load_dataset(args.data_dir, args.max_games)
    print('data', args.data_dir, 'games', games, 'samples', len(X), 'features', X.shape[1])
    if len(X) < args.min_samples:
        raise SystemExit(f'样本太少（{len(X)} < {args.min_samples}），先继续采集')
    # 按样本随机切分；跨阶段继承时仅用于本阶段验证
    rng = np.random.RandomState(20261204)
    idx = rng.permutation(len(X))
    split = int(len(X) * 0.85)
    train_idx, val_idx = idx[:split], idx[split:]
    X_train, y_train = X[train_idx], y[train_idx]
    X_val, y_val = X[val_idx], y[val_idx]

    torch.manual_seed(20261204)
    model = ValueNet(X.shape[1])
    init_path = ''
    if args.init:
        init_path = str(Path(args.init) / 'value.pt')
        state = torch.load(init_path, map_location='cpu')
        model.load_state_dict(state)
        print('warm start from', init_path)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    loss_fn = nn.BCEWithLogitsLoss()
    batch = 1024
    epochs = args.epochs
    n = len(X_train)
    history = []
    for epoch in range(epochs):
        model.train()
        perm = torch.randperm(n)
        total_loss = 0.0
        for start in range(0, n, batch):
            take = perm[start:start + batch]
            xb = torch.from_numpy(X_train[take.numpy()])
            yb = torch.from_numpy(y_train[take.numpy()])
            optimizer.zero_grad()
            loss = loss_fn(model(xb), yb)
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item()) * len(take)
        val = evaluate(model, X_val, y_val)
        history.append({'epoch': epoch + 1,
                        'train_loss': round(total_loss / n, 4), **val})
        print('epoch', epoch + 1, history[-1])

    model_dir.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), model_dir / 'value.pt')
    manifest = {
        'model': 'value_net_v0', 'created': time.strftime('%Y-%m-%d %H:%M:%S'),
        'data_dir': str(args.data_dir), 'init': init_path,
        'feature_spec': FEATURE_SPEC, 'train_samples': int(len(X_train)),
        'val_samples': int(len(X_val)), 'history': history,
        'final_val': history[-1], 'torch_version': torch.__version__,
    }
    (model_dir / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    report = Path(args.report) if args.report else ROOT / '输出报告' / '价值网络_v0_报告.md'
    report.parent.mkdir(parents=True, exist_ok=True)
    lines = ['# 价值网络训练报告', '',
             f'- 数据：{games} 局 / {len(X)} 个决策样本（`{args.data_dir}`）',
             f'- 热启动：{init_path or "无（从零训练）"}',
             f'- 特征：{X.shape[1]} 维（局面：血量/手牌/存活/牌堆/弃牌/阶段等）',
             f'- 训练/验证：{len(X_train)} / {len(X_val)}',
             f'- 验证准确率：**{history[-1]["accuracy"]:.2%}**',
             f'- 验证 AUC：**{history[-1]["auc"]:.4f}**',
             f'- 验证 LogLoss：{history[-1]["logloss"]}，Brier：{history[-1]["brier"]}',
             '', '## 训练过程', '']
    for row in history:
        lines.append(f"- epoch {row['epoch']}: loss={row['train_loss']} "
                     f"acc={row['accuracy']:.2%} auc={row['auc']:.4f}")
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (report.parent / (report.stem + '_指标.json')).write_text(
        json.dumps({'final': history[-1], 'history': history, 'data_dir': str(args.data_dir),
                    'init': init_path}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('saved', model_dir, 'report', report,
          'seconds', round(time.time() - started, 1))


if __name__ == '__main__':
    main()
