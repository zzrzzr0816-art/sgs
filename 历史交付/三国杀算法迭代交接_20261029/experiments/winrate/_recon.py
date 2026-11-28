"""Reconnaissance: which candidate sources a self-play driver must cover."""
import sys, json, time
from collections import Counter
sys.path.insert(0, r'D:\sgs')
sys.stdout.reconfigure(encoding='utf-8')
from world_model import GameWorld
from world_model import agent_api as AA

w = GameWorld(['标/虎/张飞', '标/虎/赵云', '标/主/孙权', '标/主/刘备'], seed=17)
w.command('start_match')
kinds = Counter()
crafted = Counter()
maxlen = 0
for i in range(700):
    if w.match_state['ended']:
        print('ENDED', w.match_state, 'steps', i)
        break
    pid = None
    for p in w.seat_order:
        if w.legal_actions(p):
            pid = p
            break
    if pid is None:
        print('DEADLOCK at', i)
        break
    acts = w.legal_actions(pid)
    maxlen = max(maxlen, len(acts))
    for a in acts:
        kinds[a['type']] += 1
    a = acts[0]
    w.step(a)
print('turns', w.turn_state['number'], 'steps', i)
print('kinds', dict(kinds))
print('max candidate list', maxlen)
print('hp', {p: v.hp for p, v in w.players.items()})
print('alive', {p: v.alive for p, v in w.players.items()})
