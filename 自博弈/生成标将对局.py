# -*- coding: utf-8 -*-
"""标将自博弈训练数据生成（本地 ltk 引擎，纯模拟，不碰实机）。

- 牌堆：卡牌数据/golden_2v2.json（2v2 黄金牌堆，160 张完整牌）
- 武将池：小程序武将池里 prefix=标 的 26 将（ltk 引擎缺华雄，实际 25 将）
- 双方都跑 算法包 Policy（自博弈镜像），记录每局事件/指标/评分
- 输出：输出报告/自博弈/*.jsonl（每局一行）+ 汇总 json

用法：python -X utf8 自博弈/生成标将对局.py --games 100 --seed0 1000
"""
from __future__ import annotations
import argparse, json, sys, time, traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ltk引擎.client import LtkOracleClient, LtkError
import os
os.environ.setdefault('SGS_LOCAL_WINDOWS', '1')
os.environ.setdefault('SGS_ALGO_PURE', '1')

from 算法包.ltk_policy import Policy
from 算法包.cards import profile_for


class MirrorPolicy(Policy):
    """纯镜像策略：禁用 Policy 内部的引擎 AI 覆盖（2/3 号位默认会调
    client.suggest_action，那不是自博弈）。四个座位都只用本地决策逻辑。"""

    def _ai(self, client, seat, command=None):
        return None

    def _play_hybrid(self, client, view, actions, legal=None):
        active = self._active_skill_action(client, view, legal)
        if active is not None:
            return active
        ours = self._play(view, actions)
        return ours or self._cancel('PlayCard', 'mirror: no local play')


TEAMS = {0: (1, 4), 1: (2, 3)}
TEAM_OF = {1: 0, 4: 0, 2: 1, 3: 1}
GENERALS_POOL = ROOT / '规则资产' / '小程序武将池.json'
GOLDEN_DECK = ROOT / '卡牌数据' / 'golden_2v2.json'
LTK_NAMES = {}


def golden_deck():
    data = json.loads(GOLDEN_DECK.read_text(encoding='utf-8'))
    deck = []
    for c in data.get('copies') or ():
        if c.get('printed_name') and c.get('printed_suit') and c.get('printed_rank'):
            deck.append({'name': c['printed_name'], 'suit': c['printed_suit'],
                         'number': int(c['printed_rank'])})
    return deck


def biao_names():
    pool = json.loads(GENERALS_POOL.read_text(encoding='utf-8-sig'))['generals']
    return [g['name'] for g in pool if g.get('prefix') == '标']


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
        ids = [c.get('id') for c in suggestion.get('cards') or ()
               if c.get('id') is not None]
        if command == 'AskForUseActiveSkill':
            return {'kind': 'use_skill', 'skill': 'discard_skill',
                    'cards': ids, 'targets': []}
        return {'kind': 'reply', 'value': ids}
    if kind == 'button':
        return {'kind': 'reply', 'value': suggestion.get('button')}
    if kind in ('cancel', 'pass'):
        return {'kind': 'cancel'}
    if kind == 'choice':
        return {'kind': 'reply', 'value': suggestion.get('value')}
    return None


def team_metrics(events):
    """按队伍汇总：伤害/技能/用牌/攻击牌/回合数。"""
    m = {0: {'damage': 0, 'skills': 0, 'uses': 0, 'attack_cards': 0},
         1: {'damage': 0, 'skills': 0, 'uses': 0, 'attack_cards': 0}}
    seen_skill, seen_use = set(), set()
    for e in events or ():
        if not isinstance(e, dict):
            continue
        seat = e.get('from')
        team = TEAM_OF.get(seat)
        if team is None:
            continue
        lt = e.get('log_type')
        if e.get('kind') == 'skill' and lt in ('#InvokeSkill', '#InvokeSkillTo'):
            key = (e.get('seq'), e.get('skill'))
            if key not in seen_skill:
                seen_skill.add(key)
                m[team]['skills'] += 1
        elif lt in ('#UseCardToTargets', '#UseCard', '#UseCardToCard',
                    '#ResponsePlayCard'):
            if e.get('seq') in seen_use:
                continue
            seen_use.add(e.get('seq'))
            m[team]['uses'] += 1
            card = e.get('card') or {}
            prof = profile_for(card.get('name'))
            if prof and prof.damage:
                m[team]['attack_cards'] += 1
        elif lt == '#Damage':
            try:
                m[team]['damage'] += int(e.get('arg') or 0)
            except (TypeError, ValueError):
                pass
    return m


def score_of(win, metric):
    """胜负为主 + 表现分（0~40）：伤害/技能/用牌/攻击牌 归一化封顶。"""
    def cap(x, n):
        return min(1.0, max(0.0, x / n))
    perf = (15 * cap(metric['damage'], 12)
            + 10 * cap(metric['skills'], 15)
            + 10 * cap(metric['uses'], 20)
            + 5 * cap(metric['attack_cards'], 10))
    base = 100 if win else 0
    return round(base + perf, 2), round(perf, 2)


def play_one(client, policy, seed, lineup):
    client.new_match(seed=seed, deck=golden_deck(), generals=lineup)
    stats = {'decisions': 0, 'fallbacks': 0, 'illegal': 0, 'errors': 0}
    for _ in range(1500):
        pr = client.call('pending_request')['result']
        requests = pr.get('requests') or []
        if not requests:
            break
        req = requests[0]
        seat = req.get('seat')
        command = req.get('command')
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
        try:
            client.apply(seat=seat, action=action)
        except LtkError as exc:
            stats['errors'] += 1
            stats.setdefault('error_messages', []).append(str(exc)[:100])
            try:
                client.apply(seat=seat, action={'kind': 'ai'})
            except LtkError:
                try:
                    client.apply(seat=seat, action={'kind': 'cancel'})
                except LtkError:
                    break
        state = client.observe(None)['state']
        if (state.get('match') or {}).get('ended'):
            break
    state = client.observe(None)['state']
    alive = {p.get('seat'): p.get('alive') for p in (state.get('players') or [])}
    teams_alive = {0: [s for s in TEAMS[0] if alive.get(s)],
                   1: [s for s in TEAMS[1] if alive.get(s)]}
    winner = None
    if teams_alive[0] and not teams_alive[1]:
        winner = 0
    elif teams_alive[1] and not teams_alive[0]:
        winner = 1
    try:
        events = client.call('export_events')['result'].get('events') or []
    except LtkError:
        events = []
    metrics = team_metrics(events)
    scores = {team: score_of(winner == team, metrics[team]) for team in (0, 1)}
    return {'seed': seed, 'lineup': lineup, 'ltk_names': dict(LTK_NAMES),
            'teams': {0: list(TEAMS[0]), 1: list(TEAMS[1])},
            'team_alive': teams_alive, 'winner_team': winner,
            'stats': stats, 'metrics': metrics,
            'scores': {str(k): v[0] for k, v in scores.items()},
            'perf': {str(k): v[1] for k, v in scores.items()}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--games', type=int, default=100)
    ap.add_argument('--seed0', type=int, default=1000)
    ap.add_argument('--out', type=Path, default=None)
    args = ap.parse_args()
    out_dir = ROOT / '输出报告' / '自博弈'
    out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out or out_dir / f'标将_seed{args.seed0}_{int(time.time())}.jsonl'
    client = LtkOracleClient()
    policy = MirrorPolicy()
    ltk_by_name = {str(g.get('name')): g.get('id')
                   for g in client.call('list_generals')['result'].get('generals') or ()}
    LTK_NAMES.clear()
    LTK_NAMES.update({gid: name for name, gid in ltk_by_name.items() if gid})
    pool = [ltk_by_name[name] for name in biao_names() if name in ltk_by_name]
    pool = [g for g in pool if g]
    print('标将池可用:', len(pool), file=sys.stderr)
    import random
    rows = []
    with out.open('w', encoding='utf-8') as f:
        for i in range(args.games):
            seed = args.seed0 + i
            rng = random.Random(seed)
            try:
                if len(pool) < 4:
                    raise RuntimeError('标将池不足 4 将')
                lineup = rng.sample(pool, 4)
                row = play_one(client, policy, seed, lineup)
            except Exception as error:
                row = {'seed': seed, 'error': f'{type(error).__name__}: {error}',
                       'traceback': traceback.format_exc(limit=4)}
            try:
                from 自博弈.评分 import rescore_row
                row = rescore_row(row)
            except Exception:
                pass
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            if (i + 1) % 10 == 0:
                won = sum(1 for r in rows if r.get('winner_team') is not None)
                print(f'{i+1}/{args.games} done, decided={won}',
                      file=sys.stderr, flush=True)
    decided = [r for r in rows if r.get('winner_team') is not None]
    summary = {'games': len(rows), 'decided': len(decided),
               'team0_wins': sum(1 for r in decided if r['winner_team'] == 0),
               'team1_wins': sum(1 for r in decided if r['winner_team'] == 1),
               'out': str(out)}
    (out.with_suffix('.summary.json')).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
