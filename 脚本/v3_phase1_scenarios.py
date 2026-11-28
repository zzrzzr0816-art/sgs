"""V3 Phase 1 fixed-position diagnostic, with explicit unsatisfied checks.

Run: python -X utf8 -m scripts.v3_phase1_scenarios --output 输出报告/v3_phase1_scenarios.json
The six isolated skill-less setups are narrow probes, not proof of overall play.
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from 决策引擎.v2.vanilla_test.vanilla_roster import (
    VANILLA_TEMPLATES, build_model_root, verify_isolation,
)
from 决策引擎.v3 import V3Policy
from 决策引擎.v3.planner import _pending, choose_window
from 世界模型 import GameWorld


CASES = ('draw_trick_attack_heal', 'dismantle_enemy_crossbow',
         'wine_multislash', 'hidden_hand', 'teammate_first', 'preserve_defense')


def make_world(root, actor='P1'):
    w = GameWorld(list(VANILLA_TEMPLATES), seed=17, model_root=str(root),
                  strict=True, card_rules=True)
    w.command('start_match')
    w.command('start_turn', player=actor)
    w.command('start_phase', phase='PLAY')
    for pid in w.players:
        cards = list(w.cards_in(pid, '手牌'))
        if cards:
            w.command('move_cards', uids=cards, zone='DRAW_PILE')
    assert not verify_isolation(w)
    assert all(not w.templates[p.character.template_id]['skills'] for p in w.players.values())
    return w


def give(w, name, pid):
    uid = next(uid for uid in w.zones[('DRAW_PILE', None, None)]
               if w.cards[uid].printed_name == name)
    w.command('move_cards', uids=[uid], zone='HAND', owner=pid)
    return uid


def equipment(w, name, pid):
    uid = give(w, name, pid)
    w.command('equip', player=pid, uid=uid)
    return uid


def fixture(name, root):
    actor = 'P4' if name == 'teammate_first' else 'P1'
    w = make_world(root, actor)
    if name == 'draw_trick_attack_heal':
        for card in ('无中生有', '过河拆桥', '杀', '桃'):
            give(w, card, actor)
        give(w, '闪', 'P2')
    elif name == 'dismantle_enemy_crossbow':
        for card in ('过河拆桥', '杀', '杀', '闪'):
            give(w, card, actor)
        equipment(w, '诸葛连弩', 'P2')
        for card in ('杀', '杀', '闪', '桃'):
            give(w, card, 'P2')
    elif name == 'wine_multislash':
        for card in ('酒', '杀', '杀'):
            give(w, card, actor)
        equipment(w, '诸葛连弩', actor)
        give(w, '闪', 'P2')
    elif name == 'hidden_hand':
        for card in ('杀', '杀', '闪', '桃'):
            give(w, card, actor)
        for card in ('闪', '杀', '桃', '酒'):
            give(w, card, 'P2')
    elif name == 'teammate_first':
        give(w, '杀', 'P4')
        give(w, '杀', 'P1')
        equipment(w, '青龙偃月刀', 'P1')
        give(w, '闪', 'P3')
    elif name == 'preserve_defense':
        for card in ('杀', '桃', '闪'):
            give(w, card, actor)
    else:
        raise ValueError(name)
    return w, actor


def action_view(w, action):
    params = action['parameters']
    uid = params.get('uid')
    cards = params.get('cards', [])
    return {'type': action['type'], 'actor': action['actor'],
            'card': w.cards[uid].printed_name if isinstance(uid, str) and uid in w.cards else None,
            'materials': [w.cards[uid].printed_name for uid in cards if uid in w.cards],
            'targets': params.get('targets', []), 'action_id': action['action_id']}


def observation(w, actor):
    obs = w.observe(actor)
    return {'phase': obs['phase']['phase'],
            'players': {pid: {'hp': p['hp'], 'hand_count': p['hand_count'],
                              'hand': [c['name'] for c in p['hand']] if 'hand' in p else None,
                              'equipment': [c['name'] for c in p['equipment']]}
                        for pid, p in obs['players'].items()}}


def settle_actual(w, max_steps=30):
    """Resolve public pending windows by the same local window policy."""
    steps = []
    for _ in range(max_steps):
        if w.match_state['ended'] or not _pending(w):
            return steps, True
        for pid in w.seat_order:
            actions = w.legal_actions(pid)
            if actions:
                action = choose_window(w, pid, actions)
                steps.append(action_view(w, action))
                w.step(action)
                break
        else:
            return steps, False
    return steps, False


def evaluate(name, selected, report, actions, w, after, settlements):
    ranks = report.get('rankings', [])
    routes = [[action_view(w, action) for action in route]
              for row in ranks for route in row.get('sample_routes', [])]
    card = action_view(w, selected)['card']
    if name == 'draw_trick_attack_heal':
        description = '在无濒死、无击杀窗口时选择无中生有，为后续选择补充资源'
        ok = card == '无中生有'
    elif name == 'dismantle_enemy_crossbow':
        description = '产生拆后攻击候选路线，并在实际结算时移除敌方连弩'
        ok = any(any(a['card'] == '过河拆桥' and a['targets'] == ['P2'] for a in r)
                 and any(a['card'] in ('杀', '火杀', '雷杀') for a in r) for r in routes) and '诸葛连弩' not in after['players']['P2']['equipment']
    elif name == 'wine_multislash':
        description = '所选路线包含两次杀，且酒安排在最后一刀前'
        def wine_last(route):
            cards = [a['card'] for a in route]
            slashes = [i for i, c in enumerate(cards) if c in ('杀', '火杀', '雷杀')]
            return len(slashes) >= 2 and '酒' in cards and slashes[-2] < cards.index('酒') < slashes[-1]
        chosen_rows = [row for row in ranks if row['action']['action_id'] == selected['action_id']]
        chosen_routes = [[action_view(w, a) for a in route] for row in chosen_rows for route in row.get('sample_routes', [])]
        ok = bool(chosen_routes) and all(wine_last(route) for route in chosen_routes)
    elif name == 'hidden_hand':
        description = '预测敌方闪的持有概率为非确定值，并单独提供有牌时的使用概率'
        player = report.get('belief', {}).get('players', {}).get('P2', {})
        held = player.get('physical_response_probability', {}).get('闪')
        use = player.get('use_given_physical_probability', {}).get('闪')
        ok = held is not None and 0 < held < 1 and use is not None and 0 <= use <= 1
    elif name == 'teammate_first':
        description = 'P4 的杀实际消耗 P3 的闪，所选跨回合模拟包含 P1 对 P3 的杀'
        chosen = next((row for row in ranks if row['action']['action_id'] == selected['action_id']), {})
        team = chosen.get('team_rollout', {})
        future_routes = team.get('sample_routes', [])
        def attacks_by_both(route):
            return all(any(a['actor'] == pid and a['type'] == 'USE_CARD' and
                           action_view(w, a)['card'] in ('杀', '火杀', '雷杀') and
                           a.get('parameters', {}).get('targets') == ['P3'] for a in route)
                       for pid in ('P4', 'P1'))
        responded = any(step['actor'] == 'P3' and step['type'] == 'RESPOND' and step['card'] == '闪' for step in settlements)
        ok = responded and team.get('completed', False) and bool(future_routes) and all(attacks_by_both(route) for route in future_routes)
    else:
        description = '有攻击目标时使用杀，同时保留桃和闪'
        ok = card in ('杀', '火杀', '雷杀') and not any(c in ('桃', '闪') for c in action_view(w, selected)['materials'])
    return {'criterion': description, 'passed': bool(ok),
            'scope': '固定输入上的单项探针；通过不代表一般策略有效'}


def run_case(name, root, samples=2, beam=6, depth=3):
    w, actor = fixture(name, root)
    before = observation(w, actor)
    actions = w.legal_actions(actor)
    started = time.perf_counter()
    selected, report = V3Policy(samples=samples, depth=depth, beam=beam).choose(w, actor, actions)
    elapsed = (time.perf_counter() - started) * 1000
    ranked = [{'action': action_view(w, row['action']),
               'expected_delta': row['expected_delta'], 'risk_stddev': row['risk_stddev'],
               'sample_deltas': row['sample_deltas'],
               'sample_routes': [[action_view(w, a) for a in route] for route in row['sample_routes']],
               'team_rollout': ({'completed': row['team_rollout']['completed'],
                                  'sample_deltas': row['team_rollout'].get('sample_deltas'),
                                  'traces': [{k: v for k, v in trace.items() if k != 'actions'}
                                             for trace in row['team_rollout'].get('traces', [])],
                                  'sample_routes': [[action_view(w, a) for a in route] for route in row['team_rollout'].get('sample_routes', [])]}
                                 if 'team_rollout' in row else None)}
              for row in report.get('rankings', [])]
    chosen = action_view(w, selected)
    w.step(selected)
    settlements, complete = settle_actual(w)
    after = observation(w, actor)
    check = evaluate(name, selected, report, actions, w, after, settlements)
    next_actions = w.legal_actions(actor) if complete and not w.match_state['ended'] else []
    replanned = None
    if next_actions:
        nxt, nxt_report = V3Policy(samples=samples, depth=depth, beam=beam).choose(w, actor, next_actions)
        replanned = {'action': action_view(w, nxt), 'mode': nxt_report['mode']}
    return {'case': name, 'actor': actor, 'before': before, 'selected': chosen,
            'decision_ms': round(elapsed, 2), 'mode': report.get('mode'), 'reported_depth': report.get('depth'),
            'candidates_total': len(actions), 'candidates_searched': report.get('candidates_searched'),
            'belief': report.get('belief'), 'rankings': ranked, 'check': check,
            'actual_settlement_steps': settlements, 'settlement_complete': complete,
            'after': after, 'replanned': replanned, 'isolation_problems': verify_isolation(w)}


def run_all(samples=2, beam=6, depth=3):
    with TemporaryDirectory(prefix='sgs-v3-vanilla-') as directory:
        root = build_model_root(Path(directory))
        rows = []
        for name in CASES:
            try:
                rows.append(run_case(name, root, samples=samples, beam=beam, depth=depth))
            except Exception as exc:
                rows.append({'case': name, 'error': f'{type(exc).__name__}: {exc}',
                             'check': {'passed': False, 'criterion': '场景运行未完成'}})
        return {'schema_version': 'v3-phase1-fixed-scenarios/1.0',
                'note': 'isolated skill-less GameWorld fixtures; not real games or benchmark',
                'config': {'samples': samples, 'requested_depth': depth, 'beam': beam},
                'passed': sum(row['check']['passed'] for row in rows), 'total': len(rows), 'cases': rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--samples', type=int, default=2)
    parser.add_argument('--beam', type=int, default=6)
    parser.add_argument('--depth', type=int, default=3)
    parser.add_argument('--output', type=Path, default=Path('输出报告/v3_phase1_scenarios.json'))
    args = parser.parse_args()
    result = run_all(args.samples, args.beam, args.depth)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    for row in result['cases']:
        print(row['case'], 'PASS' if row['check']['passed'] else 'FAIL', row.get('error', row['check']['criterion']))
    print(f"{result['passed']}/{result['total']} -> {args.output}")


if __name__ == '__main__':
    main()






