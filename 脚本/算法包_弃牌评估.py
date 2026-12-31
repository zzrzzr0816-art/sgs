# -*- coding: utf-8 -*-
"""弃牌决策对照：我方 hand_value 选择 vs 引擎 smart_ai 选择。

同一弃牌请求上分别取两边建议，用 hand_value 计算“弃掉的牌价值”；
弃得越少价值越好。输出每局与总体差值。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ltk引擎.client import LtkOracleClient, LtkError  # noqa: E402
from 算法包.ltk_policy import Policy, View  # noqa: E402
from 脚本.算法包_ltk批量 import golden_deck  # noqa: E402
from 算法包.hand_value import card_value  # noqa: E402


def faces_cards(view, faces):
    ids = {f.get('id') for f in faces or () if f.get('id') is not None}
    return [c for c in (view.me.get('hand') or ()) if c.get('id') in ids]


def discarded_value(view, suggestion):
    cards = suggestion.get('cost_cards') or suggestion.get('cards') or ()
    picked = faces_cards(view, cards)
    return sum(card_value(view, c) for c in picked), picked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seats', nargs='+', type=int, default=[1, 4])
    ap.add_argument('--lineup', nargs=4, required=True)
    ap.add_argument('--games', type=int, default=20)
    ap.add_argument('--seed0', type=int, default=7000)
    ap.add_argument('--out', default=None)
    args = ap.parse_args()
    ours = {s for s in args.seats}
    policy = Policy()
    rows = []
    for index in range(args.games):
        seed = args.seed0 + index
        client = LtkOracleClient()
        try:
            client.new_match(seed=seed, deck=golden_deck(), generals=args.lineup)
            decisions = 0
            delta_sum = 0.0
            better = 0
            for _ in range(800):
                pr = client.call('pending_request')['result']
                requests = pr.get('requests') or []
                if not requests:
                    break
                req = requests[0]
                seat, command = req.get('seat'), req.get('command')
                data = req.get('data')
                is_discard = (command == 'AskForUseActiveSkill'
                              and isinstance(data, list) and data and 'discard' in str(data[0]))
                if seat in ours and is_discard:
                    view_suggestion = policy.suggest(client, seat)
                    try:
                        ai = client.call('suggest_action', seat=seat)['result']
                    except LtkError:
                        ai = None
                    if view_suggestion.get('ok') and ai and ai.get('ok'):
                        view = View(client.observe(None)['state'], seat)
                        if view is not None:
                            our_value, our_cards = discarded_value(view, view_suggestion)
                            ai_value, ai_cards = discarded_value(view, ai)
                            if our_cards and ai_cards and len(our_cards) == len(ai_cards):
                                decisions += 1
                                delta_sum += ai_value - our_value
                                if our_value < ai_value - 1e-6:
                                    better += 1
                    from 脚本.算法包_ltk批量 import to_apply
                    act = to_apply(view_suggestion, command) if view_suggestion.get('ok') else None
                else:
                    from 脚本.算法包_ltk批量 import to_apply
                    if seat in ours:
                        suggestion = policy.suggest(client, seat)
                        act = to_apply(suggestion, command) if suggestion.get('ok') else None
                    else:
                        act = {'kind': 'ai'}
                if act is None:
                    act = {'kind': 'ai'}
                try:
                    client.apply(seat=seat, action=act)
                except LtkError:
                    try:
                        client.apply(seat=seat, action={'kind': 'cancel'})
                    except LtkError:
                        break
                state = client.observe(None)['state']
                if (state.get('match') or {}).get('ended'):
                    break
            rows.append({'seed': seed, 'decisions': decisions, 'delta': round(delta_sum, 2),
                         'better': better})
        finally:
            client.close()
        print(f'{index + 1}/{args.games} seed={seed} decisions={rows[-1]["decisions"]} '
              f'delta={rows[-1]["delta"]} better={rows[-1]["better"]}', flush=True)
    total = sum(r['decisions'] for r in rows)
    delta = sum(r['delta'] for r in rows)
    better = sum(r['better'] for r in rows)
    summary = {'lineup': args.lineup, 'seats': sorted(ours), 'games': len(rows),
               'decisions': total, 'better': better,
               'avg_delta': round(delta / total, 2) if total else None}
    print(json.dumps(summary, ensure_ascii=False))
    if args.out:
        Path(args.out).write_text(json.dumps({'summary': summary, 'rows': rows},
                                             ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
