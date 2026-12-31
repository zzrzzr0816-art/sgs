# -*- coding: utf-8 -*-
"""GameWorld（小程序 2v2 规则）自博弈训练数据生成。

为什么不用 ltk：ltk/FreeKill 的初始手牌/将池/技能版本和实机不一致
（实机 4/4/4/5、1 号位首轮摸 1；ltk 实测 5/4/4/5），训练会学偏。
本脚本直接使用 世界模型.GameWorld（profile: wechat_miniprogram.2v2.user_confirmed）。

- 武将池：小程序 351 将里 prefix=标 的 26 将（全部 EXECUTABLE）
- 牌堆：GameWorld 内部 2v2 牌堆（160 张，和 卡牌数据/golden_2v2.json 同池）
- 双方都跑 决策引擎.play_policy（本地启发式，不调远端/不依赖 ltk）
- 输出：每局胜负/回合/伤害/技能/用牌/评分 JSONL；可复现 seed

用法：
    python -X utf8 自博弈/GameWorld训练.py --games 40 --seed0 1 --out 输出报告/自博弈/GameWorld_标将_v1.jsonl
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld  # noqa: E402
from 世界模型.agent_api import controller  # noqa: E402
from 决策引擎 import play_policy  # noqa: E402

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
GOLDEN_DECK = ROOT / '卡牌数据' / 'golden_2v2.json'
TEAM_OF = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}
TEAM_SEATS = {0: ('P1', 'P4'), 1: ('P2', 'P3')}


def biao_templates():
    pool = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']
    return [g['id'] for g in pool if g.get('prefix') == '标']


def name_of(template_id, cache={}):
    if template_id in cache:
        return cache[template_id]
    pool = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']
    row = next((g for g in pool if g.get('id') == template_id), None)
    cache[template_id] = (row or {}).get('name') or template_id
    return cache[template_id]


def golden_name_counts():
    data = json.loads(GOLDEN_DECK.read_text(encoding='utf-8'))
    return Counter(c.get('printed_name') for c in data.get('copies') or () if c.get('printed_name'))


def all_card_zones(world):
    zone_names = [world.zones[('DRAW_PILE', None, None)]]
    for pid in world.players:
        for zname in ('HAND', 'EQUIPMENT', 'JUDGE'):
            zone_names.append(world.zones[(zname, pid, None)])
    return zone_names


def deck_check(world, golden):
    names = Counter()
    for zone in all_card_zones(world):
        for uid in zone:
            card = world.cards.get(uid)
            if card is not None:
                names[getattr(card, 'printed_name', None)] += 1
    return names == golden, {k: names.get(k, 0) - golden.get(k, 0)
                             for k in set(names) | set(golden)
                             if names.get(k, 0) != golden.get(k, 0)}


def choose_actor(world):
    pending = getattr(world, '_agent_pending', None)
    if pending:
        return pending.get('owner')
    windows = [w for w in world.response_windows if w.result is None]
    if windows:
        return windows[-1].responder
    return controller(world)


SIMPLE_TYPES = ('ADVANCE_PHASE', 'START_TURN', 'END_TURN', 'CONTINUE')


def pick_action(world, actor):
    actions = world.legal_actions(actor)
    if not actions:
        return None, 0
    if len(actions) == 1:
        return actions[0], 1
    if getattr(world, '_agent_pending', None):
        return next((a for a in actions if a.get('type') in ('PASS', 'CHOOSE')), actions[0]), len(actions)
    # 只有阶段推进这类无选择空间的动作：直接走，不构造 observation/策略评分。
    if all(str(a.get('type')) in SIMPLE_TYPES for a in actions):
        return actions[0], len(actions)
    observation = world.observe(actor)
    chosen = play_policy.choose_action(observation, actions)
    if isinstance(chosen, tuple):
        chosen = chosen[0]
    return chosen, len(actions)


def _is_trick(name):
    try:
        from 世界模型.card_models import rule_for
        rule = rule_for(name) or {}
        return str(rule.get('category') or '') in ('锦囊牌', '锦囊', 'TRICK')
    except Exception:
        return name in {'无懈可击', '铁索连环', '过河拆桥', '顺手牵羊', '无中生有',
                        '火攻', '决斗', '南蛮入侵', '万箭齐发', '桃园结义',
                        '五谷丰登', '借刀杀人', '乐不思蜀', '兵粮寸断', '闪电'}


SLASH_NAMES = {'杀', '火杀', '雷杀'}


def stats_of(world, commands_operations):
    metrics = {0: {'damage': 0, 'skills': 0, 'uses': 0, 'draws': 0,
                   'tricks': 0, 'slashes': 0, 'responses': 0},
               1: {'damage': 0, 'skills': 0, 'uses': 0, 'draws': 0,
                   'tricks': 0, 'slashes': 0, 'responses': 0}}
    for event in getattr(world, 'events', ()) or ():
        et = str(getattr(event, 'event_type', '') or '')
        source = getattr(event, 'source', None)
        team = TEAM_OF.get(source)
        if team is None:
            continue
        payload = getattr(event, 'payload', {}) or {}
        if et == 'DAMAGE':
            try:
                metrics[team]['damage'] += int(payload.get('amount') or payload.get('value') or 0)
            except (TypeError, ValueError):
                pass
        elif et == 'CARD_USE':
            name = str(payload.get('name') or '')
            metrics[team]['uses'] += 1
            if _is_trick(name):
                metrics[team]['tricks'] += 1
            elif name in SLASH_NAMES:
                metrics[team]['slashes'] += 1
        elif et == 'CARD_RESPONSE':
            metrics[team]['responses'] += 1
        elif et == 'DRAW':
            try:
                metrics[team]['draws'] += int(payload.get('count') or 0)
            except (TypeError, ValueError):
                pass
    for operation, actor in commands_operations or ():
        team = TEAM_OF.get(actor)
        if team is None:
            continue
        if operation in ('activate_skill', 'use_skill_card') or str(operation).startswith('use_skill'):
            metrics[team]['skills'] += 1
        elif operation in ('use_card', 'play_card'):
            metrics[team]['uses'] += 1
    return metrics


def winner_team_of(world):
    alive = {pid: bool(world.players[pid].alive) for pid in world.players}
    teams = {team: [pid for pid in TEAM_SEATS[team] if alive.get(pid)] for team in (0, 1)}
    if teams[0] and not teams[1]:
        return 0
    if teams[1] and not teams[0]:
        return 1
    return None


def restrict_deck(world, allowed):
    """把 160 张牌堆裁成课程子集；allowed 可以是名单或 {牌名: 张数}。"""
    pile = world.zones[('DRAW_PILE', None, None)]
    if isinstance(allowed, dict):
        limits = dict(allowed)
        used = Counter()
        keep = []
        for uid in pile:
            name = world.cards[uid].printed_name
            if name in limits and used[name] < limits[name]:
                keep.append(uid)
                used[name] += 1
    else:
        names = set(allowed or ())
        keep = [uid for uid in pile if world.cards[uid].printed_name in names]
    keep_set = set(keep)
    world.zones[('DRAW_PILE', None, None)] = keep
    for uid in [uid for uid in world.cards if uid not in keep_set]:
        world.cards.pop(uid, None)


def play_one(templates, seed, max_steps=4000, golden=None, decisions=False, explore=0.0,
             record_actions=False, model_root=None, deck_names=None, stage=None, record_v2=False):
    started = time.perf_counter()
    world = GameWorld(templates, seed=seed, model_root=model_root)
    if deck_names is not None:
        restrict_deck(world, deck_names)
    starting_choices = {p + ':' + sid: [False] * 100 for p, sid in world.standard_runtime.installed}
    world.command('start_match', skill_choices=starting_choices)
    deck_ok, deck_diff = (None, {})
    if golden is not None:
        deck_ok, deck_diff = deck_check(world, golden)
    steps = 0
    error = None
    operations = []
    decision_rows = []
    rng = random.Random(seed * 7919 + 17)
    explored_count = 0
    last_explored = False
    while not world.match_state.get('ended') and steps < max_steps:
        actor = choose_actor(world)
        try:
            action = None
            legal_count = 0
            if (actor and not getattr(world, '_agent_pending', None)
                    and explore > 0 and rng.random() < explore):
                actions = world.legal_actions(actor)
                legal_count = len(actions)
                pool = [a for a in actions if str(a.get('type')) not in
                        ('END_PLAY_PHASE', 'PASS', 'ADVANCE_PHASE')]
                if actions and (pool or True):
                    action = rng.choice(pool or actions)
                    explored_count += 1
                    last_explored = True
            if action is None and actor:
                action, legal_count = pick_action(world, actor)
                last_explored = False
        except Exception as exc:  # noqa: BLE001
            error = f'choose:{type(exc).__name__}:{exc}'
            break
        if action is None:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
            try:
                action, legal_count = pick_action(world, actor) if actor else (None, 0)
            except Exception as exc:  # noqa: BLE001
                error = f'choose2:{type(exc).__name__}:{exc}'
                break
        if action is None:
            error = 'no_legal_actions'
            break
        pre_candidates = None
        v2_vector = None
        if record_v2 and action.get('actor'):
            try:
                from 自博弈.观测v2 import state_vector
                v2_vector = state_vector(
                    world.observe(action['actor']),
                    TEAM_OF.get(action.get('actor'), 0),
                    legal_count,
                    bool(getattr(world, '_agent_pending', None)))
            except Exception:
                v2_vector = None
        if record_actions and action.get('actor'):
            try:
                pre_candidates = world.legal_actions(action.get('actor'))
            except Exception:
                pre_candidates = None
        try:
            world.step(action)
        except Exception as exc:  # noqa: BLE001
            error = f'step:{type(exc).__name__}:{exc}'
            break
        steps += 1
        operation = str(action.get('operation') or '')
        operations.append((operation, action.get('actor')))
        # 阶段推进/唯一动作这类决策不参与训练（没有任何选择空间），不再逐条落盘，
        # 省下大量 JSON/写盘开销，训练数据只保留真正有选择的决策。
        if decisions and (record_actions or legal_count > 1
                          or str(action.get('type')) not in SIMPLE_TYPES):
            if record_actions and pre_candidates is not None:
                try:
                    from 世界模型.card_models import rule_for
                except Exception:
                    rule_for = None
                candidates = []
                chosen_index = None
                params_all = [a.get('parameters') or {} for a in pre_candidates]
                for idx, cand in enumerate(pre_candidates):
                    params = params_all[idx]
                    uid = params.get('uid')
                    if isinstance(uid, dict):
                        uid = ((uid.get('subcards') or [None])[0]
                               or uid.get('card'))
                    if isinstance(uid, (list, tuple)):
                        uid = uid[0] if uid else None
                    if uid is None and params.get('cards'):
                        uid = params['cards'][0]
                        if isinstance(uid, dict):
                            uid = (uid.get('subcards') or [None])[0]
                    card_name = None
                    category = None
                    if isinstance(uid, str) and uid in world.cards:
                        card = world.cards[uid]
                        card_name = getattr(card, 'printed_name', None)
                        if rule_for is not None:
                            try:
                                category = (rule_for(card_name) or {}).get('category')
                            except Exception:
                                category = None
                    targets = params.get('targets') or []
                    if params.get('target') and not targets:
                        targets = [params['target']]
                    candidates.append({
                        'type': str(cand.get('type') or ''),
                        'operation': str(cand.get('operation') or ''),
                        'card': card_name,
                        'category': category,
                        'skill': str(params.get('skill') or ''),
                        'targets': [str(t) for t in targets],
                        'materials': len(params.get('cards') or []),
                    })
                    try:
                        if (cand.get('type') == action.get('type')
                                and cand.get('operation') == action.get('operation')
                                and (cand.get('parameters') or {}) == (action.get('parameters') or {})):
                            chosen_index = idx
                    except Exception:
                        pass
                if chosen_index is not None:
                    decision_rows_extra = {'candidates': candidates,
                                           'chosen_index': chosen_index}
            else:
                decision_rows_extra = {}
            types_counter = {}
            decision_extra = {'features_v2': v2_vector} if v2_vector is not None else {}
            decision_rows.append({
                **decision_extra,
                **decision_rows_extra,
                'step': steps,
                'round': int((world.turn_state or {}).get('round') or 0),
                'phase': str((world.phase_state or {}).get('phase') or ''),
                'actor': action.get('actor'),
                'actor_team': TEAM_OF.get(action.get('actor')),
                'hp': {pid: world.players[pid].hp for pid in world.players},
                'hand': {pid: len(world.cards_in(pid, '手牌')) for pid in world.players},
                'alive': {pid: bool(world.players[pid].alive) for pid in world.players},
                'deck': len(world.zones[('DRAW_PILE', None, None)]),
                'discard': len(world.zones[('DISCARD_PILE', None, None)]),
                'action_types': types_counter,
                'action_count': legal_count,
                'chosen': {'type': action.get('type'),
                           'operation': operation},
                'pending': bool(getattr(world, '_agent_pending', None)),
                'explored': bool(last_explored),
            })
    metrics = stats_of(world, operations)
    winner = winner_team_of(world) if world.match_state.get('ended') else None
    row = {
        'seed': seed,
        'templates': templates,
        'names': [name_of(t) for t in templates],
        'ended': bool(world.match_state.get('ended')),
        'winner_team': winner,
        'steps': steps,
        'seconds': round(time.perf_counter() - started, 2),
        'error': error,
        'deck_ok': deck_ok,
        'deck_diff': deck_diff if deck_ok is False else {},
        'metrics': {str(t): metrics[t] for t in (0, 1)},
        'final_hp': {pid: world.players[pid].hp for pid in world.players},
        'final_alive': {pid: bool(world.players[pid].alive) for pid in world.players},
        'final_hand': {pid: len(world.cards_in(pid, '手牌')) for pid in world.players},
        'rounds': int((world.turn_state or {}).get('round') or 0),
    }
    row['explore_rate'] = round(explored_count / max(1, steps), 4)
    if stage is not None:
        row['stage'] = stage
    if deck_names is not None:
        row['deck_names'] = list(deck_names)
    card_counts = Counter()
    for event in getattr(world, 'events', ()) or ():
        et = str(getattr(event, 'event_type', '') or '')
        if et == 'CARD_USE':
            name = (getattr(event, 'payload', {}) or {}).get('name')
        elif et == 'CARD_RESPONSE':
            card = getattr(event, 'card', None)
            name = getattr(world.cards.get(card), 'printed_name', None) if card else None
        else:
            name = None
        if name:
            card_counts[name] += 1
    row['card_counts'] = dict(card_counts)
    if decisions:
        row['decisions'] = decision_rows
    try:
        from 自博弈.评分 import score_team
        names_by_team = {0: [row['names'][i] for i, pid in enumerate(('P1', 'P2', 'P3', 'P4'))
                             if TEAM_OF[pid] == 0],
                         1: [row['names'][i] for i, pid in enumerate(('P1', 'P2', 'P3', 'P4'))
                             if TEAM_OF[pid] == 1]}
        row['scores_v11'] = {}
        row['perf_v11'] = {}
        for team in (0, 1):
            final, perf, detail = score_team(winner == team,
                                             metrics[team], names_by_team[team])
            row['scores_v11'][str(team)] = final
            row['perf_v11'][str(team)] = perf
            row.setdefault('score_detail', {})[str(team)] = detail
    except Exception:
        pass
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--games', type=int, default=40)
    ap.add_argument('--seed0', type=int, default=1)
    ap.add_argument('--max-steps', type=int, default=4000)
    ap.add_argument('--out', type=Path, default=None)
    ap.add_argument('--templates', nargs=4, default=None)
    ap.add_argument('--decisions', action='store_true', help='记录逐决策样本')
    ap.add_argument('--explore', type=float, default=0.0, help='ε 探索概率（0~1）')
    ap.add_argument('--actions', action='store_true', help='记录逐决策候选动作与所选')
    ap.add_argument('--features-v2', action='store_true', help='记录技能/手牌构成/装备/判定的 v2 特征')
    ap.add_argument('--pool', nargs='+', default=None,
                    help='训练池前缀，如 标 / 一将 界限 神话 万象；默认 标')
    ap.add_argument('--stage', type=int, default=0,
                    help='分阶段课程：1-5；指定后自动用课程武将/牌堆，输出到 输出报告/课程/阶段N')
    args = ap.parse_args()

    stage = args.stage or None
    model_root = None
    deck_names = None
    if stage:
        from 自博弈.课程 import stage_config, deck_counter, ensure_blank_models
        config = stage_config(stage)
        if config['generals'] == 'blank':
            model_root, pool = ensure_blank_models()
        else:
            all_generals = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']
            pool = [g['id'] for g in all_generals if g.get('prefix') == '标']
        deck_names = config['deck']
        golden = deck_counter(stage)
        out_dir = ROOT / '输出报告' / '课程' / f'阶段{stage}'
    else:
        out_dir = ROOT / '输出报告' / '自博弈'
    out_dir.mkdir(parents=True, exist_ok=True)
    default_name = (f'auto_{int(time.time())}_阶段{stage}_{args.seed0}.jsonl' if stage
                    else f'GameWorld_标将_{int(time.time())}.jsonl')
    out = args.out or out_dir / default_name
    if args.templates:
        pool = list(args.templates)
    elif not stage:
        prefixes = args.pool or ['标']
        all_generals = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']
        pool = [g['id'] for g in all_generals if g.get('prefix') in prefixes]
    if not stage:
        golden = golden_name_counts()
    rows = []
    started = time.perf_counter()
    with out.open('w', encoding='utf-8') as f:
        for i in range(args.games):
            seed = args.seed0 + i
            try:
                templates = list(args.templates) if args.templates else random.Random(seed).sample(pool, 4)
                row = play_one(templates, seed, args.max_steps, golden, args.decisions,
                               args.explore, args.actions, model_root=model_root,
                               deck_names=deck_names, stage=stage,
                               record_v2=args.features_v2)
            except Exception as exc:  # noqa: BLE001
                row = {'seed': seed, 'error': f'{type(exc).__name__}: {exc}',
                       'traceback': traceback.format_exc(limit=4)}
                if stage:
                    row['stage'] = stage
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            if (i + 1) % 5 == 0:
                done = i + 1
                print(f'{done}/{args.games} done, {round(time.perf_counter()-started,1)}s',
                      file=sys.stderr, flush=True)
    decided = [r for r in rows if r.get('winner_team') is not None]
    summary = {
        'stage': stage,
        'games': len(rows), 'decided': len(decided),
        'team0_wins': sum(1 for r in decided if r['winner_team'] == 0),
        'team1_wins': sum(1 for r in decided if r['winner_team'] == 1),
        'stalled': sum(1 for r in rows if not r.get('ended')),
        'error': sum(1 for r in rows if r.get('error')),
        'deck_mismatch': sum(1 for r in rows if r.get('deck_ok') is False),
        'out': str(out),
    }
    (out.with_suffix('.summary.json')).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
