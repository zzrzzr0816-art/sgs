# -*- coding: utf-8 -*-
"""用 ltk（新月杀）真实规则跑一局：我方座位走 算法包.ltk_policy，其余走引擎 AI。

定位：接入前自检（合法性/时延/回退率），不作为实机胜率证据。
用法：
    python -X utf8 脚本/算法包_ltk自测.py --seats 1 4 --seed 7 --max-steps 400
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ltk引擎.client import LtkOracleClient, LtkError  # noqa: E402
from 算法包.ltk_policy import Policy  # noqa: E402


def to_apply(suggestion, command):
    kind = suggestion.get('kind')
    if kind == 'card' and suggestion.get('card'):
        return {'kind': 'play_card', 'card_id': suggestion['card'].get('id'),
                'targets': suggestion.get('targets') or []}
    if kind == 'skill':
        return {'kind': 'use_skill', 'skill': suggestion.get('skill'),
                'cards': [], 'targets': suggestion.get('targets') or []}
    if kind == 'discard':
        ids = [c.get('id') for c in suggestion.get('cards') or () if c.get('id') is not None]
        if command == 'AskForUseActiveSkill':
            return {'kind': 'use_skill', 'skill': 'discard_skill', 'cards': ids, 'targets': []}
        return {'kind': 'reply', 'value': ids}
    if kind == 'button':
        return {'kind': 'reply', 'value': suggestion.get('button')}
    if kind in ('cancel', 'pass'):
        return {'kind': 'cancel'}
    if kind == 'choice':
        return {'kind': 'reply', 'value': suggestion.get('value')}
    return None


def golden_deck():
    """与 live/shadow 对齐：160 张黄金牌库。"""
    path = ROOT / '卡牌数据' / 'golden_2v2.json'
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    deck = []
    for c in data.get('copies') or ():
        name, suit, rank = c.get('printed_name'), c.get('printed_suit'), c.get('printed_rank')
        if name and suit and rank:
            deck.append({'name': name, 'suit': suit, 'number': int(rank)})
    return deck or None


def card_ids(legal):
    return {a.get('card_id') for a in (legal.get('actions') or ()) if a.get('card_id') is not None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seats', nargs='+', type=int, default=[1])
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--generals', nargs=4, default=None)
    ap.add_argument('--max-steps', type=int, default=400)
    ap.add_argument('--out', default=None)
    ap.add_argument('--no-golden', action='store_true', help='不用黄金牌库（默认使用，与实机一致）')
    args = ap.parse_args()
    ours = set(args.seats)
    policy = Policy()
    stats = {'decisions': 0, 'fallbacks': 0, 'illegal': 0, 'apply_errors': 0,
             'latency_ms': [], 'reasons': [], 'commands': {}, 'fallback_commands': {}}
    client = LtkOracleClient()
    try:
        deck = None if args.no_golden else golden_deck()
        client.new_match(seed=args.seed, generals=args.generals or [], deck=deck)
        for step in range(args.max_steps):
            pr = client.call('pending_request')['result']
            reqs = pr.get('requests') or []
            if not reqs:
                break
            req = reqs[0]
            seat = req.get('seat')
            command = req.get('command')
            if seat in ours:
                stats['decisions'] += 1
                stats['commands'][command] = stats['commands'].get(command, 0) + 1
                started = time.perf_counter()
                suggestion = policy.suggest(client, seat)
                stats['latency_ms'].append((time.perf_counter() - started) * 1000)
                legal = client.legal_actions(seat=seat)
                action = to_apply(suggestion, command) if suggestion.get('ok') else None
                if action and action.get('kind') == 'play_card':
                    if action.get('card_id') not in card_ids(legal):
                        stats['illegal'] += 1
                        action = None
                if action is None:
                    stats['fallbacks'] += 1
                    stats['fallback_commands'][command] = stats['fallback_commands'].get(command, 0) + 1
                    action = {'kind': 'ai'}
                else:
                    stats['reasons'].append({
                        'seat': seat, 'command': command,
                        'reason': suggestion.get('reason'),
                        'kind': suggestion.get('kind'),
                        'card': (suggestion.get('card') or {}).get('name'),
                        'targets': suggestion.get('targets') or [],
                    })
            else:
                action = {'kind': 'ai'}
            try:
                client.apply(seat=seat, action=action)
            except LtkError:
                stats['apply_errors'] += 1
                try:
                    client.apply(seat=seat, action={'kind': 'ai'})
                except LtkError:
                    break
            state = client.observe(None)['state']
            if (state.get('match') or {}).get('ended'):
                break
        state = client.observe(None)['state']
        players = state.get('players') or []
        alive = {p.get('seat'): p.get('alive') for p in players}
        team_alive = {0: [s for s in (1, 4) if alive.get(s)],
                      1: [s for s in (2, 3) if alive.get(s)]}
        stats['winner_team'] = 0 if team_alive[1] == [] and team_alive[0] else (
            1 if team_alive[0] == [] and team_alive[1] else None)
        stats['team_alive'] = team_alive
        stats['turns'] = (state.get('turn') or 0)
    finally:
        client.close()
    lat = sorted(stats['latency_ms'])
    if lat:
        stats['latency_median_ms'] = round(lat[len(lat) // 2], 1)
        stats['latency_p95_ms'] = round(lat[min(len(lat) - 1, int(len(lat) * 0.95))], 1)
    stats['ours'] = sorted(ours)
    stats['generals'] = args.generals
    text = json.dumps(stats, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
