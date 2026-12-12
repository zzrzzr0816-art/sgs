# -*- coding: utf-8 -*-
"""价值网络 A/B：启发式 vs 价值网络一步前瞻（PLAY 阶段）。

A = play_policy 全阶段
B = PLAY 阶段用价值网络对每个候选动作做一步前瞻，其余阶段同 A
随机分配 A/B 到 1/4 或 2/3 队，消除座位偏差。
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from torch import nn  # noqa: E402

from 世界模型 import GameWorld  # noqa: E402
from 世界模型.agent_api import controller, fork  # noqa: E402
from 决策引擎 import play_policy  # noqa: E402

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
MODEL_DIR = ROOT / '模型' / '20261204_value_v0'
TEAM_SEATS = {0: ('P1', 'P4'), 1: ('P2', 'P3')}
TEAM_OF = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}
PHASES = ('PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL', 'MULLIGAN',
          'SELECT_GENERAL', 'UNKNOWN', 'OTHER')


class ValueNet(nn.Module):
    def __init__(self, in_dim):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 128), nn.ReLU(),
            nn.Linear(128, 64), nn.ReLU(),
            nn.Linear(64, 1))

    def forward(self, x):
        return self.net(x)


def phase_of(value):
    value = str(value or '')
    if value in PHASES:
        return value
    if not value:
        return 'UNKNOWN'
    return 'OTHER'


def features_from_world(world, actor_team, action_count=0, pending=False):
    seats = ('P1', 'P2', 'P3', 'P4')
    t0 = ('P1', 'P4')
    t1 = ('P2', 'P3')
    hp = {pid: max(0, world.players[pid].hp) for pid in seats}
    hand = {pid: len(world.cards_in(pid, '手牌')) for pid in seats}
    alive = {pid: bool(world.players[pid].alive) for pid in seats}
    deck = len(world.zones[('DRAW_PILE', None, None)])
    discard = len(world.zones[('DISCARD_PILE', None, None)])
    round_no = int((world.turn_state or {}).get('round') or 0)
    phase = phase_of((world.phase_state or {}).get('phase'))
    scalars = [
        min(10.0, float(round_no)) / 10.0,
        min(160.0, float(deck)) / 160.0,
        min(160.0, float(discard)) / 160.0,
        float(actor_team),
        sum(hp[k] for k in t0) / 8.0,
        sum(hand[k] for k in t0) / 10.0,
        sum(1 for k in t0 if alive[k]) / 2.0,
        sum(hp[k] for k in t1) / 8.0,
        sum(hand[k] for k in t1) / 10.0,
        sum(1 for k in t1 if alive[k]) / 2.0,
        min(20, action_count) / 20.0,
        1.0 if pending else 0.0,
        0.0,
    ]
    seat_values = []
    for seat in seats:
        seat_values.extend([
            min(4.0, hp[seat]) / 4.0,
            min(10, hand[seat]) / 10.0,
            1.0 if alive[seat] else 0.0,
        ])
    phase_onehot = [1.0 if phase == item else 0.0 for item in PHASES]
    return scalars + seat_values + phase_onehot


def load_model(model_dir=None):
    root = Path(model_dir) if model_dir else MODEL_DIR
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    in_dim = 13 + 12 + len(PHASES)
    model = ValueNet(in_dim)
    model.load_state_dict(torch.load(root / 'value.pt', map_location='cpu'))
    model.eval()
    return model


def value_of(model, world, actor_team, action_count=0):
    with torch.no_grad():
        x = torch.tensor([features_from_world(world, actor_team, action_count)],
                         dtype=torch.float32)
        return float(torch.sigmoid(model(x)).item())


def choose_actor(world):
    pending = getattr(world, '_agent_pending', None)
    if pending:
        return pending.get('owner')
    windows = [w for w in world.response_windows if w.result is None]
    if windows:
        return windows[-1].responder
    return controller(world)


def heuristic_action(world, actor):
    actions = world.legal_actions(actor)
    if not actions:
        return None
    if getattr(world, '_agent_pending', None):
        return next((a for a in actions if a.get('type') in ('PASS', 'CHOOSE')), actions[0])
    chosen = play_policy.choose_action(world.observe(actor), actions)
    if isinstance(chosen, tuple):
        chosen = chosen[0]
    return chosen


def value_action(world, actor, model, max_candidates=24):
    actions = world.legal_actions(actor)
    if not actions:
        return None
    if getattr(world, '_agent_pending', None):
        return next((a for a in actions if a.get('type') in ('PASS', 'CHOOSE')), actions[0])
    phase = str((world.phase_state or {}).get('phase') or '')
    if phase != 'PLAY':
        return heuristic_action(world, actor)
    actor_team = TEAM_OF.get(actor)
    base = value_of(model, world, actor_team)
    candidates = actions
    if len(candidates) > max_candidates:
        # 优先保留出牌/技能，END 放最后；仅评估前 N 个，避免深拷贝太多
        use = [a for a in candidates if a.get('type') != 'END_PLAY_PHASE']
        end = [a for a in candidates if a.get('type') == 'END_PLAY_PHASE']
        candidates = (use[:max_candidates - 1] + end) if end else use[:max_candidates]
    end_score = None
    best_non_end = None
    for action in candidates:
        try:
            fork_world = fork(world)
            fork_world.step(action)
            value = value_of(model, fork_world, actor_team)
        except Exception:
            continue
        # actor_team 视角：team0 赢的概率；team1 要反过来
        score = value if actor_team == 0 else 1.0 - value
        if action.get('type') == 'END_PLAY_PHASE':
            end_score = score if end_score is None else max(end_score, score)
        elif best_non_end is None or score > best_non_end[0]:
            best_non_end = (score, action)
    # 一步前瞻的价值网络容易“过度保守”→ 总是结束出牌阶段。
    # 只有结束出牌明显更优时才结束，否则必须使用一个非结束动作。
    if best_non_end is not None and (end_score is None or end_score - best_non_end[0] < 0.03):
        return best_non_end[1]
    if best_non_end is not None:
        return best_non_end[1]
    if end_score is not None:
        return heuristic_action(world, actor)
    return heuristic_action(world, actor)


def play(world, policy_of_seat, model, max_steps=3000):
    steps = 0
    error = None
    while not world.match_state.get('ended') and steps < max_steps:
        actor = choose_actor(world)
        if actor is None:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
        if actor is None:
            error = 'no_legal_actions'
            break
        if policy_of_seat(actor) == 'value':
            action = value_action(world, actor, model)
        else:
            action = heuristic_action(world, actor)
        if action is None:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
            action = (value_action(world, actor, model) if actor and policy_of_seat(actor) == 'value'
                      else heuristic_action(world, actor) if actor else None)
        if action is None:
            error = 'no_action'
            break
        try:
            world.step(action)
        except Exception as exc:  # noqa: BLE001
            error = f'step:{type(exc).__name__}:{exc}'
            break
        steps += 1
    alive = {pid: bool(world.players[pid].alive) for pid in world.players}
    teams = {t: [p for p in TEAM_SEATS[t] if alive.get(p)] for t in (0, 1)}
    winner = 0 if teams[0] and not teams[1] else 1 if teams[1] and not teams[0] else None
    return {'steps': steps, 'error': error, 'winner_team': winner,
            'ended': bool(world.match_state.get('ended'))}


def biao_templates():
    pool = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']
    return [g['id'] for g in pool if g.get('prefix') == '标']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--games', type=int, default=40)
    ap.add_argument('--seed0', type=int, default=400001)
    ap.add_argument('--out', type=Path, default=None)
    ap.add_argument('--model-dir', type=Path, default=None)
    args = ap.parse_args()
    out = args.out or (ROOT / '输出报告' / '自博弈' /
                       f'对抗_价值_{time.strftime("%Y%m%d_%H%M%S")}.jsonl')
    out.parent.mkdir(parents=True, exist_ok=True)
    model = load_model(args.model_dir)
    pool = biao_templates()
    rows = []
    with out.open('w', encoding='utf-8') as f:
        for i in range(args.games):
            seed = args.seed0 + i
            rng = random.Random(seed)
            templates = rng.sample(pool, 4)
            value_team = rng.randrange(2)
            started = time.perf_counter()
            world = GameWorld(templates, seed=seed)
            choices = {p + ':' + sid: [False] * 100
                       for p, sid in world.standard_runtime.installed}
            world.command('start_match', skill_choices=choices)
            result = play(world, lambda actor: 'value' if TEAM_OF.get(actor) == value_team else 'fast',
                          model)
            row = {'seed': seed, 'templates': templates, 'value_team': value_team,
                   'seconds': round(time.perf_counter() - started, 2), **result,
                   'value_won': result['winner_team'] == value_team,
                   'fast_won': result['winner_team'] == (1 - value_team)}
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            print(f'{i+1}/{args.games} value wins='
                  f'{sum(1 for r in rows if r["value_won"])}', file=sys.stderr, flush=True)
    decided = [r for r in rows if r.get('winner_team') is not None]
    summary = {
        'games': len(rows), 'decided': len(decided),
        'value_wins': sum(1 for r in decided if r['value_won']),
        'fast_wins': sum(1 for r in decided if r['fast_won']),
        'value_winrate': round(sum(1 for r in decided if r['value_won']) / max(1, len(decided)), 4),
        'unfinished': len(rows) - len(decided),
        'errors': sum(1 for r in rows if r.get('error')),
        'avg_seconds': round(sum(r['seconds'] for r in rows) / max(1, len(rows)), 1),
        'out': str(out),
    }
    (out.with_suffix('.summary.json')).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
