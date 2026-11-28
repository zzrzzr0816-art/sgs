"""Pinned user-text boundary Zhang Jiao / Zhen Ji; no hidden decisions."""
from .drafted_skills import enabled

JIAO='boundary.界张角'
ZHEN='boundary.界甄姬'
GIDS={JIAO,ZHEN}
PINS={JIAO:'a1da4b441cf608045701f0e5c6c7df69a933fa7483a6a8547f37c0e082956627',
      ZHEN:'5f13239105df08227032242bb7e04a6a9cf235aac7ae65d751957601a37a2a0c'}

def extend(state,actor,actions):
    w=state['response_window']
    if w.get('skill_choice','').startswith('boundary_'):
        actions[:]=[{'candidate_id':f'A{i:03d}','actor':actor,'targets':[],**c,
                     'context':{'window_id':w['window_id']}} for i,c in enumerate(w['choices'])]
        return actions
    if (enabled(state,actor,ZHEN) and w.get('active') and w.get('card_name')=='闪'
            and not w.get('response_forbidden')):
        for c in state['my_hand']:
            if c.get('suit') in {'spade','club'}:
                actions.append({'candidate_id':f'A{len(actions):03d}','actor':actor,
                    'type':w['required_operation'],'targets':[],'subcards':[c['uid']],
                    'effective_card_name':'闪','virtual':True,'source_skill':ZHEN+'.skill_2',
                    'context':{'is_response':True,'window_id':w['window_id']}})
    return actions
