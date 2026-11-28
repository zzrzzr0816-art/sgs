"""Probe: can GameWorld run a full self-play game with a random policy?"""
import sys, json, random, time, traceback
sys.path.insert(0, r'D:\sgs')

from world_model import GameWorld, RuleError

ROOT = r'D:\sgs'

def template(name):
    if '/' in name:
        return name
    index = json.loads(open(ROOT + r'\模型\角色索引.json', encoding='utf8').read())
    return next(r['template_id'] for r in index['characters'] if r['template_id'].startswith('标/') and r['name'] == name)

tids = [template('张飞'), template('赵云'), template('孙权'), template('刘备')]
print('tids', tids)
w = GameWorld(tids, seed=17)
print('players', {p: (v.team, v.hp, v.character.template_id) for p, v in w.players.items()})
print('state', {k: v for k, v in w.match_state.items()})
