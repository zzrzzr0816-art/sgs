"""Golden-pool trick candidates. Hidden cards never become candidate UIDs."""
from .equipment import equipment_name,attack_range
from .rules import distance

DELAYED={'乐不思蜀','兵粮寸断','闪电'}
TRICKS=DELAYED|{'无中生有','过河拆桥','顺手牵羊','决斗','火攻','借刀杀人',
    '南蛮入侵','万箭齐发','桃园结义','五谷丰登','无懈可击','铁索连环'}

def validate_judgment(players):
    errors=[]
    for pid,p in players.items():
        names=[]
        for c in p.get('judgment',[]):
            if not isinstance(c,dict) or not c.get('uid') or c.get('name') not in DELAYED:
                errors.append(f'{pid}.judgment:未知延时锦囊或缺UID')
            else:names.append(c['name'])
        if len(set(names))!=len(names):errors.append(f'{pid}.judgment:重复延时锦囊')
    return errors

def action_order(state,actor,include_self=False):
    ring=state['seat_order'];i=ring.index(actor)
    order=ring[i:]+ring[:i]
    return [pid for pid in order if state['players'][pid]['alive'] and (include_self or pid!=actor)]

def trick_candidates(state,actor,actions):
    w=state['response_window']
    if w['active']:
        if w.get('kind')=='trick_choice':
            actions.clear()
            for c in w['choices']:
                actions.append({'candidate_id':f'A{len(actions):03d}','actor':actor,'targets':[],**c,
                                'context':{'window_id':w['window_id']}})
        return actions
    def add(card,targets):
        actions.append({'candidate_id':f'A{len(actions):03d}','type':'use_card','actor':actor,
                        'card_uid':card['uid'],'effective_card_name':card['name'],'targets':targets})
    for c in state['my_hand']:
        name=c['name']
        if name=='无中生有':add(c,[actor])
        elif name in {'南蛮入侵','万箭齐发'}:add(c,action_order(state,actor))
        elif name in {'桃园结义','五谷丰登'}:add(c,action_order(state,actor,True))
        elif name=='闪电':
            if all(j['name']!=name for j in state['players'][actor]['judgment']):add(c,[actor])
        elif name in {'决斗','火攻','过河拆桥','顺手牵羊','乐不思蜀','兵粮寸断','借刀杀人'}:
            for pid,p in state['players'].items():
                if not p['alive']:continue
                if name=='火攻':
                    # When targeting oneself the used Fire Attack will already have left hand.
                    if p.get('hand_count',0)>(1 if pid==actor else 0):add(c,[pid])
                    continue
                if pid==actor:continue
                if name in {'顺手牵羊','兵粮寸断'} and distance(state,actor,pid)>1:continue
                if name in {'过河拆桥','顺手牵羊'} and not (p.get('hand_count',0) or p['equipment'] or p['judgment']):continue
                if name in DELAYED and any(j['name']==name for j in p['judgment']):continue
                if name=='借刀杀人':
                    if not equipment_name(state,pid,'weapon'):continue
                    for victim,v in state['players'].items():
                        if victim!=pid and v['alive'] and distance(state,pid,victim)<=attack_range(state,pid):add(c,[pid,victim])
                else:add(c,[pid])
    return actions
