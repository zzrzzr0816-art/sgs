# -*- coding: utf-8 -*-
"""对抗测试：启发式策略 vs 搜索策略（交换座位，公平比较）。

- A = 决策引擎.play_policy（贪心启发式，快）
- B = 决策引擎.RealtimeSearch（带搜索，慢但更强）
- 每对局用同一组武将、同一 seed 跑两局：A 在 1/4 队、A 在 2/3 队，
  消除 1/4 vs 2/3 的座位偏差。
- 输出每局 JSONL + 汇总（A/B 胜场、胜率、平均耗时、僵局/错误）。

用法：
    python -X utf8 自博弈/对抗测试.py --pairs 10 --seed0 90001 --out 输出报告/自博弈/对抗_搜索A.jsonl
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld  # noqa: E402
from 世界模型.agent_api import controller  # noqa: E402
from 决策引擎 import play_policy  # noqa: E402
from 决策引擎.realtime_search import RealtimeSearch  # noqa: E402

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
TEAM_SEATS = {0: ('P1', 'P4'), 1: ('P2', 'P3')}
TEAM_OF = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}


def biao_templates():
    pool = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']
    return [g['id'] for g in pool if g.get('prefix') == '标']


def choose_actor(world):
    pending = getattr(world, '_agent_pending', None)
    if pending:
        return pending.get('owner')
    windows = [w for w in world.response_windows if w.result is None]
    if windows:
        return windows[-1].responder
    return controller(world)


def fast_action(world, actor):
    actions = world.legal_actions(actor)
    if not actions:
        return None
    if getattr(world, '_agent_pending', None):
        return next((a for a in actions if a.get('type') in ('PASS', 'CHOOSE')), actions[0])
    chosen = play_policy.choose_action(world.observe(actor), actions)
    if isinstance(chosen, tuple):
        chosen = chosen[0]
    return chosen


def search_action(world, actor, searcher):
    actions = world.legal_actions(actor)
    if not actions:
        return None
    if getattr(world, '_agent_pending', None):
        return next((a for a in actions if a.get('type') in ('PASS', 'CHOOSE')), actions[0])
    try:
        chosen, _ = searcher.choose(world, actor)
    except Exception:
        chosen = None
    if chosen is None:
        return fast_action(world, actor)
    return chosen


def play(world, policy_of_seat, searcher, max_steps=3000):
    steps = 0
    error = None
    while not world.match_state.get('ended') and steps < max_steps:
        actor = choose_actor(world)
        if actor is None:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
        if actor is None:
            error = 'no_legal_actions'
            break
        kind = policy_of_seat(actor)
        try:
            action = (search_action(world, actor, searcher)
                      if kind == 'search' else fast_action(world, actor))
        except Exception as exc:  # noqa: BLE001
            action = None
            error = f'choose:{type(exc).__name__}:{exc}'
        if action is None:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
            if actor is None:
                error = error or 'no_legal_actions'
                break
            kind = policy_of_seat(actor)
            try:
                action = (search_action(world, actor, searcher)
                          if kind == 'search' else fast_action(world, actor))
            except Exception as exc:  # noqa: BLE001
                action = None
                error = f'choose2:{type(exc).__name__}:{exc}'
        if action is None:
            error = error or 'no_action'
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--games', type=int, default=100)
    ap.add_argument('--seed0', type=int, default=90001)
    ap.add_argument('--search-ms', type=int, default=20)
    ap.add_argument('--search-nodes', type=int, default=200)
    ap.add_argument('--out', type=Path, default=None)
    args = ap.parse_args()
    out = args.out or (ROOT / '输出报告' / '自博弈' /
                       f'对抗_搜索_{int(time.time())}.jsonl')
    out.parent.mkdir(parents=True, exist_ok=True)
    pool = biao_templates()
    searcher = RealtimeSearch(decision_ms=args.search_ms, max_nodes=args.search_nodes)
    rows = []
    with out.open('w', encoding='utf-8') as f:
        for i in range(args.games):
            seed = args.seed0 + i
            rng = random.Random(seed)
            templates = rng.sample(pool, 4)
            a_team = rng.randrange(2)
            b_team = 1 - a_team
            started = time.perf_counter()
            world = GameWorld(templates, seed=seed)
            choices = {p + ':' + sid: [False] * 100
                       for p, sid in world.standard_runtime.installed}
            world.command('start_match', skill_choices=choices)
            result = play(world, lambda actor: 'search'
                          if TEAM_OF.get(actor) == b_team else 'fast', searcher)
            row = {'seed': seed, 'templates': templates, 'A_team': a_team,
                   'B_team': b_team, 'seconds': round(time.perf_counter() - started, 2),
                   **result,
                   'A_won': result['winner_team'] == a_team,
                   'B_won': result['winner_team'] == b_team}
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            if (i + 1) % 5 == 0:
                print(f'{i+1}/{args.games} games, A wins='
                      f'{sum(1 for r in rows if r["A_won"])}', file=sys.stderr, flush=True)
    decided = [r for r in rows if r.get('winner_team') is not None]
    summary = {
        'games': len(rows), 'decided': len(decided),
        'A_wins': sum(1 for r in decided if r.get('A_won')),
        'B_wins': sum(1 for r in decided if r.get('B_won')),
        'unfinished': sum(1 for r in rows if r.get('winner_team') is None),
        'errors': sum(1 for r in rows if r.get('error')),
        'avg_seconds': round(sum(r['seconds'] for r in rows) / max(1, len(rows)), 2),
        'out': str(out),
    }
    (out.with_suffix('.summary.json')).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
