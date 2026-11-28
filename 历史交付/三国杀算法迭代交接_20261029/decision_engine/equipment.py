"""Golden-pool equipment rules, separate slots and optional choice windows."""
from itertools import combinations

WEAPONS={'诸葛连弩':1,'青釭剑':2,'雌雄双股剑':2,'古锭刀':2,'寒冰剑':2,
         '丈八蛇矛':3,'青龙偃月刀':3,'贯石斧':3,'方天画戟':4,'朱雀羽扇':4,'麒麟弓':5}
ARMORS={'八卦阵','仁王盾','藤甲','白银狮子'}
OFFENSIVE={'赤兔','大宛','紫骍'}
DEFENSIVE={'绝影','的卢','爪黄飞电','骅骝'}
EQUIPMENT=set(WEAPONS)|ARMORS|OFFENSIVE|DEFENSIVE

def slot(name):
    if name in WEAPONS:return 'weapon'
    if name in ARMORS:return 'armor'
    if name in OFFENSIVE:return 'offensive_horse'
    if name in DEFENSIVE:return 'defensive_horse'
    raise ValueError('未知装备：'+str(name))

def equipped(state,pid,kind):
    return next((c for c in state['players'][pid]['equipment'] if slot(c['name'])==kind),None)

def equipment_name(state,pid,kind):
    c=equipped(state,pid,kind)
    return c['name'] if c else None

def attack_range(state,pid):
    return WEAPONS.get(equipment_name(state,pid,'weapon'),1)

def validate_equipment(players):
    result=[]
    for pid,p in players.items():
        slots=[]
        for card in p.get('equipment',[]):
            if not isinstance(card,dict) or not card.get('uid') or card.get('name') not in EQUIPMENT:
                result.append(f'{pid}.equipment:未知装备或缺实体UID');continue
            slots.append(slot(card['name']))
        if len(slots)!=len(set(slots)):result.append(f'{pid}.equipment:重复装备栏')
    return result

def effective_color(cards):
    colors={('red' if c.get('suit') in {'heart','diamond'} else 'black' if c.get('suit') in {'spade','club'} else None) for c in cards}
    return next(iter(colors)) if len(colors)==1 else None

def equipment_candidates(state,actor,actions):
    w=state['response_window']
    def add(kind,**extra):
        a={'candidate_id':f'A{len(actions):03d}','type':kind,'actor':actor,'targets':[],**extra};actions.append(a)
    if w['active']:
        if w.get('kind')=='equipment_choice':
            choices=w['choices']
            actions.clear()
            for choice in choices:add(choice['type'],**{k:v for k,v in choice.items() if k!='type'},context={'window_id':w['window_id']})
        elif w.get('kind') in {'slash','trick_response'} and w.get('card_name')=='闪' and not w.get('response_forbidden') and not w.get('armor_attempted') and not w.get('ignore_armor') and equipment_name(state,actor,'armor')=='八卦阵':
            add('activate_equipment',source_equipment='八卦阵',context={'window_id':w['window_id']})
        if w.get('card_name')=='杀' and w.get('kind') in {'trick_response','collateral'}:
            weapon=equipment_name(state,actor,'weapon')
            if weapon=='丈八蛇矛':
                for pair in combinations(state['my_hand'],2):
                    add(w['required_operation'],source_equipment=weapon,virtual=True,effective_card_name='杀',
                        subcards=[c['uid'] for c in pair],targets=[w['target']] if w['kind']=='collateral' else [],
                        context={'is_response':True,'window_id':w['window_id']})
            if weapon=='朱雀羽扇' and w.get('kind')=='collateral':
                for a in list(actions):
                    if a.get('effective_card_name')=='杀':
                        actions.append({**a,'candidate_id':f'A{len(actions):03d}','effective_card_name':'火杀','conversion_equipment':weapon})
        return actions
    from .rules import distance
    hand=state['my_hand'];weapon=equipment_name(state,actor,'weapon')
    for c in hand:
        if c['name'] in EQUIPMENT:add('use_card',card_uid=c['uid'],effective_card_name=c['name'],targets=[actor])
    from .skills import SkillRuntime
    if weapon=='丈八蛇矛' and (state['slash_used']==0 or SkillRuntime.slash_quota_unlimited(state,actor)):
        for pair in combinations(hand,2):
            for pid,p in state['players'].items():
                if pid!=actor and p['alive'] and (distance(state,actor,pid)<=attack_range(state,actor) or SkillRuntime.slash_no_distance(state,actor)):
                    add('use_card',source_equipment=weapon,virtual=True,effective_card_name='杀',
                        subcards=[c['uid'] for c in pair],targets=[pid],
                        forbid_dodge=SkillRuntime.has(state,actor,'standard.huang_zhong') and len(hand)-2>=p['hand_count'])
    originals=list(actions)
    for a in originals:
        if a.get('effective_card_name') not in {'杀','火杀','雷杀'} or a['type']!='use_card':continue
        if weapon=='朱雀羽扇' and a['effective_card_name']=='杀':
            b={**a,'candidate_id':f'A{len(actions):03d}','effective_card_name':'火杀','conversion_equipment':weapon};actions.append(b)
        if weapon=='方天画戟' and not a.get('virtual') and len(hand)==1:
            targets=[pid for pid,p in state['players'].items() if p['alive'] and pid!=actor and (a.get('ignore_distance') or distance(state,actor,pid)<=attack_range(state,actor))]
            for count in (2,3):
                for group in combinations(targets,count):
                    b={**a,'candidate_id':f'A{len(actions):03d}','targets':list(group),'additional_targets_equipment':weapon};actions.append(b)
    return actions
