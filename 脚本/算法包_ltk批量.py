# -*- coding: utf-8 -*-
"""本地 ltk 批量评测：我方座位用 算法包，其余用引擎 AI。

用法：
    python -X utf8 脚本/算法包_ltk批量.py --seats 1 4 --games 20 --seed0 100 --out 输出报告/算法包_ltk_评测.json
    python -X utf8 脚本/算法包_ltk批量.py --seats 0   --games 20 --seed0 100 --out 输出报告/算法包_ltk_对照.json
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
from 算法包.draft import Frame, draft_team  # noqa: E402
import random  # noqa: E402

TEAM_OF = {1: 0, 4: 0, 2: 1, 3: 1}


def golden_deck():
    path = ROOT / '卡牌数据' / 'golden_2v2.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    deck = []
    for c in data.get('copies') or ():
        if c.get('printed_name') and c.get('printed_suit') and c.get('printed_rank'):
            deck.append({'name': c['printed_name'], 'suit': c['printed_suit'],
                         'number': int(c['printed_rank'])})
    return deck


def to_apply(suggestion, command):
    kind = suggestion.get('kind')
    if kind == 'card' and suggestion.get('card'):
        return {'kind': 'play_card', 'card_id': suggestion['card'].get('id'),
                'targets': suggestion.get('targets') or []}
    if kind == 'skill':
        cards = suggestion.get('cost_cards') or suggestion.get('cards') or []
        return {'kind': 'use_skill', 'skill': suggestion.get('skill'),
                'cards': [c.get('id') for c in cards if c.get('id') is not None],
                'targets': suggestion.get('targets') or []}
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


def build_draft(client, rng, ours, enemy_mode="random"):
    """模拟选将：我方按座次算法选；敌方默认随机（近似 ltk AI 选将）。"""
    generals = client.call("list_generals")["result"].get("generals") or []
    pool = [(g["id"], g["name"]) for g in generals
            if g.get("name") and "士兵" not in g["name"] and g["name"] != "暗将"]
    sample = rng.sample(pool, min(20, len(pool)))
    frames0 = [Frame(*item) for item in sample[:10]]
    frames1 = [Frame(*item) for item in sample[10:20]]
    used = {frame.id for frame in frames0 + frames1}
    if ours & {1, 4}:
        our_frames, enemy_frames = frames0, frames1
        our_seats, enemy_seats = [1, 4], [2, 3]
    else:
        our_frames, enemy_frames = frames1, frames0
        our_seats, enemy_seats = [2, 3], [1, 4]
    import os as _os
    threshold = float(_os.environ.get('SGS_DRAFT_THRESHOLD', '0.55'))
    picks = draft_team(our_frames, our_seats, pool, rng, threshold=threshold, used=used)
    if enemy_mode == "ours":
        enemy_picks = draft_team(enemy_frames, enemy_seats, pool, rng, used=used)
    else:
        chosen = rng.sample(enemy_frames, 2)
        enemy_picks = {seat: (frame.id, frame.name)
                       for seat, frame in zip(enemy_seats, chosen)}
        used.update(frame.id for frame in chosen)
    lineup = [None] * 4
    for seat, (gid, _name) in {**picks, **enemy_picks}.items():
        lineup[seat - 1] = gid
    return lineup


def play_one(client, policy, ours, seed, max_steps, lineup=None):
    client.new_match(seed=seed, deck=golden_deck(), generals=lineup or [])
    stats = {'decisions': 0, 'fallbacks': 0, 'illegal': 0, 'errors': 0,
             'turns': 0}
    started = time.perf_counter()
    last_current = None
    for _ in range(max_steps):
        pr = client.call('pending_request')['result']
        requests = pr.get('requests') or []
        if not requests:
            break
        req = requests[0]
        seat = req.get('seat')
        command = req.get('command')
        if seat in ours:
            stats['decisions'] += 1
            try:
                suggestion = policy.suggest(client, seat)
            except Exception:
                suggestion = {'ok': False}
            action = to_apply(suggestion, command) if suggestion.get('ok') else None
            if action and action.get('kind') == 'play_card':
                legal = client.legal_actions(seat=seat)
                ids = {a.get('card_id') for a in (legal.get('actions') or ())}
                if action.get('card_id') not in ids:
                    stats['illegal'] += 1
                    action = None
            if action is None:
                stats['fallbacks'] += 1
                action = {'kind': 'ai'}
        else:
            action = {'kind': 'ai'}
        try:
            client.apply(seat=seat, action=action)
            consecutive_errors = 0
        except LtkError as exc:
            stats['errors'] += 1
            stats.setdefault('error_messages', []).append(str(exc)[:120])
            # 引擎 AI 在个别请求上会崩（smart_ai prompt nil）：用本地策略替这一手
            recovered = False
            try:
                suggestion = policy.suggest(client, seat)
                fallback = to_apply(suggestion, command) if suggestion.get('ok') else None
                if fallback:
                    client.apply(seat=seat, action=fallback)
                    recovered = True
            except LtkError:
                pass
            if not recovered:
                try:
                    client.apply(seat=seat, action={'kind': 'cancel'})
                    recovered = True
                except LtkError:
                    pass
            if not recovered:
                stats['_consecutive'] = stats.get('_consecutive', 0) + 1
                if stats['_consecutive'] >= 5:
                    break
            else:
                stats['_consecutive'] = 0
            continue
        state = client.observe(None)['state']
        current = (state.get('current') or {}).get('seat')
        if current in ours and current != last_current:
            stats['turns'] += 1
        last_current = current
        if (state.get('match') or {}).get('ended'):
            break
    state = client.observe(None)['state']
    alive = {p.get('seat'): p.get('alive') for p in (state.get('players') or [])}
    teams = {0: [s for s in (1, 4) if alive.get(s)],
             1: [s for s in (2, 3) if alive.get(s)]}
    if teams[0] and not teams[1]:
        winner = 0
    elif teams[1] and not teams[0]:
        winner = 1
    else:
        winner = None
    # 技能/手牌/伤害指标：从引擎事件统计
    from 算法包.cards import profile_for
    try:
        events = client.call('export_events')['result'].get('events') or []
    except LtkError:
        events = []
    skills, uses, damage, attack_cards = 0, 0, 0, 0
    rounds, total_turns = 0, 0
    turn_seats = []
    seen_skill, seen_use = set(), set()
    for event in events:
        if not isinstance(event, dict):
            continue
        log_type = event.get('log_type')
        if log_type == '$RoundStart':
            rounds += 1
            continue
        if log_type == '$TurnStart':
            total_turns += 1
            if isinstance(event.get('from'), int):
                turn_seats.append(event['from'])
            continue
        seat = event.get('from')
        if seat not in ours:
            continue
        if event.get('kind') == 'skill' and log_type in ('#InvokeSkill', '#InvokeSkillTo'):
            key = (event.get('seq'), event.get('skill'))
            if key not in seen_skill:
                seen_skill.add(key)
                skills += 1
        elif log_type in ('#UseCardToTargets', '#UseCard', '#UseCardToCard', '#ResponsePlayCard'):
            if event.get('seq') in seen_use:
                continue
            seen_use.add(event.get('seq'))
            uses += 1
            card = event.get('card') or {}
            profile = profile_for(card.get('name'))
            if profile and profile.damage:
                attack_cards += 1
        elif log_type == '#Damage':
            try:
                damage += int(event.get('arg') or 0)
            except (TypeError, ValueError):
                pass
    if turn_seats:
        wraps = sum(1 for prev, cur in zip(turn_seats, turn_seats[1:]) if cur <= prev)
        rounds = max(rounds, wraps + 1)
    final_hand = sum(int((p.get('hand_count') or 0)) for p in (state.get('players') or [])
                     if p.get('seat') in ours)
    stats.update({'seed': seed, 'winner_team': winner, 'team_alive': teams,
                  'seconds': round(time.perf_counter() - started, 2),
                  'skills': skills, 'cards_used': uses, 'attack_cards': attack_cards,
                  'damage': damage, 'final_hand': final_hand,
                  'rounds': rounds, 'total_turns': total_turns})
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seats', nargs='+', type=int, default=[1, 4])
    ap.add_argument('--games', type=int, default=20)
    ap.add_argument('--seed0', type=int, default=100)
    ap.add_argument('--max-steps', type=int, default=800)
    ap.add_argument('--lineup', nargs=4, default=None, help='固定四将：座位1-4')
    ap.add_argument('--draft', action='store_true', help='模拟选将：10 框 + 每框一次换将')
    ap.add_argument('--enemy-draft', choices=['random', 'ours'], default='random')
    ap.add_argument('--out', default=None)
    args = ap.parse_args()
    ours = {s for s in args.seats if s in TEAM_OF}
    our_team = TEAM_OF.get(next(iter(ours))) if ours else 0   # 对照模式统计队伍 A
    policy = Policy()
    rows = []
    for index in range(args.games):
        seed = args.seed0 + index
        client = LtkOracleClient()
        try:
            lineup = args.lineup
            if args.draft:
                lineup = build_draft(client, random.Random(seed), ours, args.enemy_draft)
            row = play_one(client, policy, ours, seed, args.max_steps, lineup)
            row['lineup'] = lineup
        finally:
            client.close()
        rows.append(row)
        print(f'{index + 1}/{args.games} seed={seed} winner={row["winner_team"]} '
              f'dec={row["decisions"]} fb={row["fallbacks"]} err={row["errors"]} '
              f'{row["seconds"]}s', flush=True)
    decided = [r for r in rows if r['winner_team'] is not None]
    wins = sum(1 for r in decided if r['winner_team'] == our_team) if our_team is not None else 0
    summary = {
        'seats': sorted(ours),
        'our_team': our_team,
        'games': len(rows),
        'decided': len(decided),
        'wins': wins,
        'win_rate': round(wins / len(decided), 3) if decided else None,
        'avg_seconds': round(sum(r['seconds'] for r in rows) / len(rows), 2),
        'decisions': sum(r['decisions'] for r in rows),
        'fallbacks': sum(r['fallbacks'] for r in rows),
        'illegal': sum(r['illegal'] for r in rows),
        'errors': sum(r['errors'] for r in rows),
        'turns': sum(r.get('turns', 0) for r in rows),
        'skills': sum(r.get('skills', 0) for r in rows),
        'cards_used': sum(r.get('cards_used', 0) for r in rows),
        'attack_cards': sum(r.get('attack_cards', 0) for r in rows),
        'damage': sum(r.get('damage', 0) for r in rows),
        'final_hand': sum(r.get('final_hand', 0) for r in rows),
        'rounds': sum(r.get('rounds', 0) for r in rows),
        'total_turns': sum(r.get('total_turns', 0) for r in rows),
        'rows': rows,
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding='utf-8')
    print(json.dumps({k: summary[k] for k in
                      ('seats', 'decided', 'wins', 'win_rate', 'fallbacks', 'illegal', 'errors')},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
