# -*- coding: utf-8 -*-
"""策略网络试点 v0：局面+候选动作 -> 打分，按行为数据做 listwise 模仿。

数据：输出报告/自博弈/策略数据_*.jsonl（GameWorld训练 --actions 采集）
输出：模型/20261204_policy_v0/{policy.pt,manifest.json} + 报告
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from torch import nn  # noqa: E402

from 自博弈.训练价值网络 import features as state_features  # noqa: E402

DATA_DIR = ROOT / '输出报告' / '自博弈'
MODEL_DIR = ROOT / '模型' / '20261204_policy_v0'

ACTION_TYPES = ['USE_CARD', 'ACTIVATE_SKILL', 'END_PLAY_PHASE', 'ADVANCE_PHASE',
                'PASS', 'RESPOND', 'DISCARD', 'START_TURN', 'END_TURN',
                'SELECT_CARD', 'USE_EQUIPMENT', 'USE_SKILL_CARD',
                'USE_WEAPON_CARD', 'CONTINUE', 'RESCUE', 'REVEAL_CARD']
CATEGORIES = ['基本牌', '锦囊牌', '武器', '防具', '坐骑（+1）', '坐骑（-1）', '其他']
CATEGORY_INDEX = {name: index for index, name in enumerate(CATEGORIES)}
TEAM_OF = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}
MAX_CANDIDATES = 24


def bucket(text, size):
    total = 0
    for ch in str(text or ''):
        total = (total * 131 + ord(ch)) % size
    return total


def action_features(action, actor_team):
    action = action or {}
    types = str(action.get('type') or '')
    operations = str(action.get('operation') or '')
    category = str(action.get('category') or '')
    skill = str(action.get('skill') or '')
    card = str(action.get('card') or '')
    targets = [str(t) for t in (action.get('targets') or [])]
    friendly = enemy = self_target = 0
    for target in targets:
        team = TEAM_OF.get(target)
        if team is None:
            continue
        if target == f'P{1 if actor_team == 0 else 2}':
            pass
        if team == actor_team:
            friendly += 1
        else:
            enemy += 1
    # self target: actor seat not stored in action; approximate via team+friendly
    values = [1.0 if types == name else 0.0 for name in ACTION_TYPES]
    values += [1.0 if operations == name.lower() else 0.0 for name in ACTION_TYPES]
    values += [1.0 if category == name else 0.0 for name in CATEGORIES]
    values += [0.0] * (len(CATEGORIES) - len(values))
    # 以上会错位，重新严格拼装
    values = []
    values += [1.0 if types == name else 0.0 for name in ACTION_TYPES]
    values += [1.0 if operations == name.lower() else 0.0 for name in ACTION_TYPES]
    values += [1.0 if category == name else 0.0 for name in CATEGORIES]
    skill_bucket = [0.0] * 32
    if skill:
        skill_bucket[bucket(skill, 32)] = 1.0
    card_bucket = [0.0] * 64
    if card:
        card_bucket[bucket(card, 64)] = 1.0
    target_features = [
        min(4, len(targets)) / 4.0,
        min(2, friendly) / 2.0,
        min(2, enemy) / 2.0,
        1.0 if len(targets) == 0 else 0.0,
        min(3, int(action.get('materials') or 0)) / 3.0,
        1.0 if types == 'END_PLAY_PHASE' else 0.0,
    ]
    return values + skill_bucket + card_bucket + target_features


def load_dataset(data_dir=None):
    data_root = Path(data_dir) if data_dir else DATA_DIR
    decisions = []
    games = 0
    for path in sorted(data_root.rglob('策略数据_*.jsonl')):
        for line in path.read_text(encoding='utf-8', errors='ignore').split('\n'):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if row.get('winner_team') not in (0, 1):
                continue
            game_decisions = []
            for decision in row.get('decisions') or ():
                candidates = decision.get('candidates')
                chosen = decision.get('chosen_index')
                if not candidates or chosen is None:
                    continue
                if chosen >= len(candidates):
                    continue
                state = state_features(decision)
                actor_team = int(decision.get('actor_team') or 0)
                actions = [action_features(c, actor_team) for c in candidates]
                game_decisions.append((state, actions, int(chosen)))
            if game_decisions:
                games += 1
                decisions.extend(game_decisions)
    return decisions, games


class PolicyNet(nn.Module):
    def __init__(self, state_dim, action_dim):
        super().__init__()
        self.state_fc = nn.Sequential(nn.Linear(state_dim, 64), nn.ReLU())
        self.action_fc = nn.Sequential(nn.Linear(action_dim, 64), nn.ReLU())
        self.out = nn.Sequential(nn.Linear(128, 64), nn.ReLU(), nn.Linear(64, 1))

    def forward(self, states, actions):
        # states: [B, S]; actions: [B, A, act_dim]
        state_h = self.state_fc(states).unsqueeze(1)
        action_h = self.action_fc(actions)
        return self.out(torch.cat([state_h.expand(-1, actions.shape[1], -1),
                                   action_h], dim=-1)).squeeze(-1)


def evaluate(model, data):
    top1 = top3 = total = 0
    model.eval()
    with torch.no_grad():
        for state, actions, chosen in data:
            s = torch.tensor([state], dtype=torch.float32)
            a = torch.tensor([actions], dtype=torch.float32)
            logits = model(s, a)[0]
            order = torch.argsort(logits, descending=True).tolist()
            total += 1
            if order[0] == chosen:
                top1 += 1
            if chosen in order[:3]:
                top3 += 1
    return {'top1': round(top1 / max(1, total), 4),
            'top3': round(top3 / max(1, total), 4), 'samples': total}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--data-dir', type=str, default=str(DATA_DIR))
    ap.add_argument('--out-dir', type=str, default=str(MODEL_DIR))
    ap.add_argument('--report', type=str, default='')
    ap.add_argument('--init', type=str, default='')
    ap.add_argument('--epochs', type=int, default=4)
    ap.add_argument('--min-samples', type=int, default=500)
    args = ap.parse_args()

    started = time.time()
    data, games = load_dataset(args.data_dir)
    print('data', args.data_dir, 'games', games, 'decisions', len(data))
    if len(data) < args.min_samples:
        raise SystemExit(f'数据太少（{len(data)} < {args.min_samples}）')
    rng = np.random.RandomState(20261204)
    index = rng.permutation(len(data))
    split = int(len(data) * 0.85)
    train = [data[i] for i in index[:split]]
    val = [data[i] for i in index[split:]]
    state_dim = len(train[0][0])
    action_dim = len(train[0][1][0])
    print('state_dim', state_dim, 'action_dim', action_dim)

    torch.manual_seed(20261204)
    model = PolicyNet(state_dim, action_dim)
    init_path = ''
    if args.init:
        init_path = str(Path(args.init) / 'policy.pt')
        model.load_state_dict(torch.load(init_path, map_location='cpu'))
        print('warm start from', init_path)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
    loss_fn = nn.CrossEntropyLoss()
    epochs = args.epochs
    batch = 64
    history = []
    for epoch in range(epochs):
        model.train()
        perm = rng.permutation(len(train))
        total_loss = 0.0
        for start in range(0, len(train), batch):
            idxs = perm[start:start + batch]
            states = torch.tensor([train[i][0] for i in idxs], dtype=torch.float32)
            max_len = max(len(train[i][1]) for i in idxs)
            actions = torch.zeros(len(idxs), max_len, action_dim)
            for row, i in enumerate(idxs):
                acts = train[i][1]
                actions[row, :len(acts)] = torch.tensor(acts, dtype=torch.float32)
            labels = torch.tensor([train[i][2] for i in idxs], dtype=torch.long)
            logits = model(states, actions)
            mask = torch.arange(max_len).unsqueeze(0) >= torch.tensor(
                [len(train[i][1]) for i in idxs]).unsqueeze(1)
            logits = logits.masked_fill(mask, -1e9)
            loss = loss_fn(logits, labels)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item()) * len(idxs)
        metrics = evaluate(model, val)
        history.append({'epoch': epoch + 1,
                        'train_loss': round(total_loss / len(train), 4), **metrics})
        print('epoch', epoch + 1, history[-1])

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), out_dir / 'policy.pt')
    manifest = {
        'model': 'policy_net_v0', 'created': time.strftime('%Y-%m-%d %H:%M:%S'),
        'data_dir': str(args.data_dir), 'init': init_path,
        'action_types': ACTION_TYPES, 'categories': CATEGORIES,
        'state_dim': state_dim, 'action_dim': action_dim,
        'games': games, 'decisions': len(data),
        'train_decisions': len(train), 'val_decisions': len(val),
        'history': history, 'final_val': history[-1],
        'torch_version': torch.__version__,
    }
    (out_dir / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    report = Path(args.report) if args.report else ROOT / '输出报告' / '策略网络_v0_报告.md'
    report.parent.mkdir(parents=True, exist_ok=True)
    lines = ['# 策略网络训练报告', '',
             f'- 数据：{games} 局 / {len(data)} 个带候选动作的决策（`{args.data_dir}`）',
             f'- 热启动：{init_path or "无（从零训练）"}',
             f'- 训练/验证：{len(train)} / {len(val)}',
             f'- 动作 top-1 模仿准确率：**{history[-1]["top1"]:.2%}**',
             f'- 动作 top-3 模仿准确率：**{history[-1]["top3"]:.2%}**',
             '', '## 训练过程', '']
    for row in history:
        lines.append(f"- epoch {row['epoch']}: loss={row['train_loss']} "
                     f"top1={row['top1']:.2%} top3={row['top3']:.2%}")
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('saved', out_dir, 'report', report,
          'seconds', round(time.time() - started, 1))


if __name__ == '__main__':
    main()
