# -*- coding: utf-8 -*-
"""策略网络 v0 A/B：启发式 vs 策略网络（PLAY 阶段打分选动作）。"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import torch  # noqa: E402

from 世界模型 import GameWorld  # noqa: E402
from 世界模型.agent_api import controller  # noqa: E402
from 决策引擎 import play_policy  # noqa: E402
from 自博弈.训练策略网络 import (  # noqa: E402
    MODEL_DIR, PolicyNet, action_features, ACTION_TYPES, CATEGORIES,
)
from 自博弈.对抗_价值网络 import (  # noqa: E402
    TEAM_OF, TEAM_SEATS, choose_actor, features_from_world,
)

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'


def load_policy(model_dir=None):
    root = Path(model_dir) if model_dir else MODEL_DIR
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    model = PolicyNet(manifest['state_dim'], manifest['action_dim'])
    model.load_state_dict(torch.load(root / 'policy.pt', map_location='cpu'))
    model.eval()
    return model


def world_action_features(world, action, actor_team):
    params = action.get('parameters') or {}
    uid = params.get('uid')
    if isinstance(uid, dict):
        uid = (uid.get('subcards') or [None])[0]
    card_name = category = None
    if isinstance(uid, str) and uid in world.cards:
        card = world.cards[uid]
        card_name = getattr(card, 'printed_name', None)
        try:
            from 世界模型.card_models import rule_for
            category = (rule_for(card_name) or {}).get('category')
        except Exception:
            category = None
    targets = params.get('targets') or []
    if params.get('target') and not targets:
        targets = [params['target']]
    descriptor = {
        'type': str(action.get('type') or ''),
        'operation': str(action.get('operation') or ''),
        'card': card_name,
        'category': category,
        'skill': str(params.get('skill') or ''),
        'targets': [str(t) for t in targets],
        'materials': len(params.get('cards') or []),
    }
    return action_features(descriptor, actor_team)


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


def policy_action(world, actor, model):
    actions = world.legal_actions(actor)
    if not actions:
        return None
    if getattr(world, '_agent_pending', None):
        return next((a for a in actions if a.get('type') in ('PASS', 'CHOOSE')), actions[0])
    phase = str((world.phase_state or {}).get('phase') or '')
    if phase != 'PLAY':
        return heuristic_action(world, actor)
    actor_team = TEAM_OF.get(actor) or 0
    state = features_from_world(world, actor_team, action_count=len(actions))
    try:
        action_rows = [world_action_features(world, action, actor_team) for action in actions]
        with torch.no_grad():
            states = torch.tensor([state], dtype=torch.float32)
            action_tensor = torch.tensor([action_rows], dtype=torch.float32)
            logits = model(states, action_tensor)[0]
        index = int(torch.argmax(logits).item())
        return actions[index]
    except Exception:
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
        if policy_of_seat(actor) == 'policy':
            action = policy_action(world, actor, model)
        else:
            action = heuristic_action(world, actor)
        if action is None:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
            action = (policy_action(world, actor, model) if actor and policy_of_seat(actor) == 'policy'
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
    ap.add_argument('--games', type=int, default=24)
    ap.add_argument('--seed0', type=int, default=800001)
    ap.add_argument('--out', type=Path, default=None)
    ap.add_argument('--model-dir', type=Path, default=None)
    args = ap.parse_args()
    out = args.out or (ROOT / '输出报告' / '自博弈' /
                       f'对抗_策略v0_{time.strftime("%Y%m%d_%H%M%S")}.jsonl')
    out.parent.mkdir(parents=True, exist_ok=True)
    model = load_policy(args.model_dir)
    pool = biao_templates()
    rows = []
    with out.open('w', encoding='utf-8') as f:
        for i in range(args.games):
            seed = args.seed0 + i
            rng = random.Random(seed)
            templates = rng.sample(pool, 4)
            policy_team = rng.randrange(2)
            started = time.perf_counter()
            world = GameWorld(templates, seed=seed)
            choices = {p + ':' + sid: [False] * 100
                       for p, sid in world.standard_runtime.installed}
            world.command('start_match', skill_choices=choices)
            result = play(world, lambda actor: 'policy'
                          if TEAM_OF.get(actor) == policy_team else 'fast', model)
            row = {'seed': seed, 'templates': templates, 'policy_team': policy_team,
                   'seconds': round(time.perf_counter() - started, 2), **result,
                   'policy_won': result['winner_team'] == policy_team,
                   'fast_won': result['winner_team'] == (1 - policy_team)}
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            print(f'{i+1}/{args.games} policy wins='
                  f'{sum(1 for r in rows if r["policy_won"])}', file=sys.stderr, flush=True)
    decided = [r for r in rows if r.get('winner_team') is not None]
    summary = {
        'games': len(rows), 'decided': len(decided),
        'policy_wins': sum(1 for r in decided if r['policy_won']),
        'fast_wins': sum(1 for r in decided if r['fast_won']),
        'policy_winrate': round(sum(1 for r in decided if r['policy_won']) / max(1, len(decided)), 4),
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
