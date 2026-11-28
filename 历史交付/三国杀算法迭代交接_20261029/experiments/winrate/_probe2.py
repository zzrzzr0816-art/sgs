"""Probe 2: full self-play with a simple policy using agent_api.observe/legal_actions/step."""
import sys, json, random, time, traceback
sys.path.insert(0, r'D:\sgs')

from world_model import GameWorld
from world_model import agent_api as AA

ROOT = r'D:\sgs'

def template(name):
    if '/' in name:
        return name
    index = json.loads(open(ROOT + r'\模型\角色索引.json', encoding='utf8').read())
    return next(r['template_id'] for r in index['characters'] if r['template_id'].startswith('标/') and r['name'] == name)

def who_can_act(w):
    """Return list of players with >=1 legal action."""
    out = []
    for pid in w.players:
        try:
            acts = AA.legal_actions(w, pid)
        except Exception as e:
            raise
        if acts:
            out.append(pid)
    return out

def run(seed=17, max_steps=400, verbose=False):
    tids = [template('张飞'), template('赵云'), template('孙权'), template('刘备')]
    w = GameWorld(tids, seed=seed)
    rng = random.Random(seed)
    log = []
    for step_i in range(max_steps):
        if w.match_state['ended']:
            return {'ended': True, 'winner': w.match_state['winner'], 'steps': step_i, 'log': log}
        candidates = []
        for pid in w.players:
            acts = AA.legal_actions(w, pid)
            for a in acts:
                candidates.append((pid, a))
        if not candidates:
            return {'ended': False, 'stuck': 'NO_ACTIONS', 'steps': step_i, 'log': log}
        pid, a = rng.choice(candidates)
        try:
            AA.apply_action(w, a)
        except Exception as e:
            return {'ended': False, 'stuck': 'ERROR', 'error': repr(e), 'action': a,
                    'trace': traceback.format_exc(), 'steps': step_i, 'log': log}
        log.append({'step': step_i, 'actor': pid, 'type': a['type'], 'op': a['operation']})
    return {'ended': False, 'stuck': 'MAX_STEPS', 'steps': max_steps, 'log': log}

if __name__ == '__main__':
    t0 = time.time()
    r = run()
    print('elapsed', round(time.time()-t0, 2))
    print({k: v for k, v in r.items() if k != 'log'})
    if 'trace' in r: print(r['trace'])
    print('log tail:', json.dumps(r['log'][-15:], ensure_ascii=False))
    print('steps', len(r['log']))
