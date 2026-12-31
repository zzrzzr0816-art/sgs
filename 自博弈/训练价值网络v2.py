# -*- coding: utf-8 -*-
"""比较 32 维旧特征与 134 维 Observation v2（技能/手牌/装备/判定）的价值网络。

用法：
    python -X utf8 自博弈/训练价值网络v2.py --data-dir 输出报告/课程/v2数据
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from torch import nn  # noqa: E402

from 自博弈.训练价值网络 import ValueNet, evaluate, features as old_features  # noqa: E402


class ValueNetV2(nn.Module):
    def __init__(self, in_dim):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 192), nn.ReLU(),
            nn.Linear(192, 96), nn.ReLU(),
            nn.Linear(96, 1),
        )

    def forward(self, x):
        return self.net(x)


def load_games(data_dir):
    games = []
    for path in sorted(Path(data_dir).glob('*.jsonl')):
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
            games.append((1.0 if winner == 0 else 0.0, decisions))
    return games


def build(games):
    old_x, new_x, y = [], [], []
    for label, decisions in games:
        for decision in decisions:
            vector = decision.get('features_v2')
            if not vector:
                continue
            old_x.append(old_features(decision))
            new_x.append(vector)
            y.append(label)
    return (np.asarray(old_x, dtype=np.float32), np.asarray(new_x, dtype=np.float32),
            np.asarray(y, dtype=np.float32).reshape(-1, 1))


def train(model, X_train, y_train, X_val, y_val, epochs=12):
    torch.manual_seed(20261205)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    loss_fn = nn.BCEWithLogitsLoss()
    batch = 512
    n = len(X_train)
    history = []
    for epoch in range(epochs):
        model.train()
        perm = torch.randperm(n)
        total = 0.0
        for start in range(0, n, batch):
            take = perm[start:start + batch]
            xb = torch.from_numpy(X_train[take.numpy()])
            yb = torch.from_numpy(y_train[take.numpy()])
            optimizer.zero_grad()
            loss = loss_fn(model(xb), yb)
            loss.backward()
            optimizer.step()
            total += float(loss.item()) * len(take)
        val = evaluate(model, X_val, y_val)
        history.append({'epoch': epoch + 1, 'train_loss': round(total / n, 4), **val})
    return history


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data-dir', default=str(ROOT / '输出报告' / '课程' / 'v2数据'))
    ap.add_argument('--out-dir', default=str(ROOT / '模型' / '价值网络_v2'))
    ap.add_argument('--report', default=str(ROOT / '输出报告' / '课程' / '价值网络v2_报告.md'))
    ap.add_argument('--epochs', type=int, default=12)
    ap.add_argument('--min-games', type=int, default=20)
    args = ap.parse_args()

    started = time.time()
    games = load_games(args.data_dir)
    if len(games) < args.min_games:
        raise SystemExit(f'对局太少（{len(games)}）')
    rng = np.random.RandomState(20261205)
    order = rng.permutation(len(games))
    split = int(len(games) * 0.85)
    train_games = [games[i] for i in order[:split]]
    val_games = [games[i] for i in order[split:]]
    old_train, new_train, y_train = build(train_games)
    old_val, new_val, y_val = build(val_games)
    print('games', len(games), 'samples', len(new_train) + len(new_val),
          'v2_dim', new_train.shape[1])

    old_model = ValueNet(old_train.shape[1])
    old_history = train(old_model, old_train, y_train, old_val, y_val, args.epochs)
    new_model = ValueNetV2(new_train.shape[1])
    new_history = train(new_model, new_train, y_train, new_val, y_val, args.epochs)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save(new_model.state_dict(), out_dir / 'value.pt')
    manifest = {
        'model': 'value_net_v2', 'created': time.strftime('%Y-%m-%d %H:%M:%S'),
        'data_dir': str(args.data_dir), 'feature_dim': int(new_train.shape[1]),
        'games': len(games), 'train_samples': int(len(new_train)),
        'val_samples': int(len(new_val)),
        'old_history': old_history, 'new_history': new_history,
    }
    (out_dir / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')

    old_final, new_final = old_history[-1], new_history[-1]
    lines = ['# 价值网络 v2（技能条件化）对比', '',
             f'- 数据：{len(games)} 局 / {len(new_train) + len(new_val)} 条决策',
             f'- v2 特征：{new_train.shape[1]} 维（含技能/手牌构成/装备/判定）',
             f'- 训练/验证：{len(new_train)} / {len(new_val)}',
             '',
             '| 特征 | 验证准确率 | AUC | LogLoss |',
             '|---|---|---|---|',
             f'| 旧 32 维 | {old_final["accuracy"]:.2%} | {old_final["auc"]:.4f} | {old_final["logloss"]} |',
             f'| v2 {new_train.shape[1]} 维 | {new_final["accuracy"]:.2%} | {new_final["auc"]:.4f} | {new_final["logloss"]} |',
             '', '## v2 训练过程', '']
    for row in new_history:
        lines.append(f"- epoch {row['epoch']}: loss={row['train_loss']} "
                     f"acc={row['accuracy']:.2%} auc={row['auc']:.4f}")
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'old': old_final, 'new': new_final, 'report': str(report)},
                     ensure_ascii=False))
    print('seconds', round(time.time() - started, 1))


if __name__ == '__main__':
    main()
