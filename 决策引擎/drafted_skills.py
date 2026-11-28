"""Exact user-text skill actions for the four team-private drafted generals."""
from itertools import combinations
from .equipment import EQUIPMENT,attack_range
from .rules import distance

DIAO='limited.谋貂蝉'
CHEN='annual.陈宫'
MA='limited.谋马超'
CAO='annual.曹冲'
GIDS={DIAO,CHEN,MA,CAO}
PINS={DIAO:'5f28ab41e0df451dca0f88bf52b77ddc96d5f1b09099257d455ea67db7eab737',
      CHEN:'34fb54405a068a3850179010f8bdfde64938b108cee8ceb4bdc0e6aeb9d09509',
      MA:'397cb8dd133d508314e7b7c4edf73a748431110785b3d9d8832a05387e1f2b9e',
      CAO:'a4483c3b2333754060fbc2a888baf146b515578cc1dc85010f4e8a1e8c091456'}

def enabled(state,actor,gid,locked=False):
    p=state['players'][actor]
    return (p['alive'] and p.get('general_id')==gid and p.get('skill_state')=='user_text_enabled'
            and p.get('skill_revision')=='user_text_20261005'
            and (locked or not p.get('turn_disabled_nonlocked',False)))

def extend(state,actor,actions):
    w=state['response_window']
    if w.get('skill_choice','').startswith('draft_'):
        actions.clear()
        for c in w['choices']:
            actions.append({'candidate_id':f'A{len(actions):03d}','actor':actor,'targets':[],**c,
                            'context':{'window_id':w['window_id']}})
        return actions
    if w['active']:return actions
    used=state.get('phase_skill_used',{}).get(actor,[])
    resources=state['my_hand']+state['players'][actor]['equipment']
    others=[p for p in state['seat_order'] if p!=actor and state['players'][p]['alive']]
    def add(gid,cards,targets):
        actions.append({'candidate_id':f'A{len(actions):03d}','type':'activate_skill','actor':actor,
                        'source_skill':gid+'.skill_1','subcards':[c['uid'] for c in cards],'targets':targets})
    if enabled(state,actor,DIAO) and 'lijian' not in used:
        for size in range(2,len(others)+1):
            for targets in combinations(others,size):
                for cost in combinations(resources,size-2):add(DIAO,cost,list(targets))
    if enabled(state,actor,CHEN) and 'mingce' not in used:
        for c in resources:
            if c['name'] not in EQUIPMENT|{'杀','火杀','雷杀'}:continue
            for recipient in others:
                for victim,p in state['players'].items():
                    if victim!=recipient and p['alive']:add(CHEN,[c],[recipient,victim])
    return actions
