"""Reproducible fixed-position diagnostic, not a match benchmark."""
import json
from pathlib import Path
from 脚本.benchmark_world_models import base, give, settle
from 决策引擎.v3 import V3Policy
from 决策引擎.play_policy import choose_action

w = base()
for name in ('无中生有', '过河拆桥', '杀', '酒', '桃', '闪'):
    give(w, name)
give(w, '闪', 'P2')
give(w, '杀', 'P2')
weapon = give(w, '诸葛连弩', 'P2')
w.command('equip', player='P2', uid=weapon)
p = V3Policy(samples=4, depth=2)
actions = w.legal_actions('P1')
old, _ = choose_action(w.observe('P1'), actions)
selected, report = p.choose(w, 'P1', actions)
before = {'hp': {pid: player.hp for pid, player in w.players.items()},
          'hand_counts': {pid: len(w.cards_in(pid, '手牌')) for pid in w.players}}
w.step(selected)
settle(w)
after = {'hp': {pid: player.hp for pid, player in w.players.items()},
         'hand_counts': {pid: len(w.cards_in(pid, '手牌')) for pid in w.players}}
actions2 = w.legal_actions('P1')
reselected, rereport = p.choose(w, 'P1', actions2) if actions2 else (None, None)
result = {'fixture': 'existing benchmark base uses installed generals; diagnostic only, not a vanilla match',
          'old_action': old, 'v3_action': selected, 'before': before, 'after': after,
          'replanned_action': reselected, 'report': report, 'replanning': rereport}
out = Path('输出报告/v3_fixed_position_diagnostic.json')
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print('old', old)
print('v3', selected)
print('before', before, 'after', after)
print('replan', reselected)
print('results', [(x['action']['type'], x['expected_delta'], [len(p) for p in x['sample_routes']]) for x in report['rankings'][:5]])
print('saved', out)
