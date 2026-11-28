"""Small observation projection; canonical actions and executable IR stay intact."""
from copy import deepcopy
from world_model.action_context import action_facts,target_fact

FACT_DEFAULTS={'skill_id':None,'selected_name':None,'targets':[],'selected_cards':[],
               'card_rule_references':[],'effect_status':'NOT_RESOLVED'}

def project(observation,actions,card_rules):
    obs=deepcopy(observation)
    obs['public_history']=obs.get('public_history',[])[-30:]
    players={pid:target_fact(obs,pid) for pid in obs.get('players',{})}
    cards={}
    for p in obs.get('players',{}).values():
        for zone in ('hand','equipment','judge'):
            for c in p.get(zone,[]):
                cards[c['uid']]={'zone':zone,'owner':p['player_id'],'card':deepcopy(c.get('effective',c)),
                                 'printed':{k:deepcopy(v) for k,v in c.items() if k!='effective'}}
    rows=[]
    for i,a in enumerate(actions):
        facts=action_facts(obs,a)
        facts['targets']=[f['player_id'] if f.get('player_id') in players else f for f in facts['targets']]
        # Attributes are visible only if already present in the observation.
        params=a['parameters'];fields=params.get('answer') if isinstance(params.get('answer'),dict) else params
        materials=fields.get('cards',fields.get('uids',[]))
        materials=list(materials) if isinstance(materials,list) else []
        uid=fields.get('uid',fields.get('card'))
        if uid is not None:materials.append(uid)
        facts['selected_cards']=[{'card_ref':materials[j]} if j<len(materials) and isinstance(materials[j],str) and materials[j] in cards
                                 else f for j,f in enumerate(facts['selected_cards'])]
        facts.pop('living_chained_players',None)
        facts={k:v for k,v in facts.items() if k not in FACT_DEFAULTS or v!=FACT_DEFAULTS[k]}
        rows.append({'candidate_id':f'A{i:03d}','type':a['type'],'operation':a['operation'],
                     'parameters':deepcopy(a['parameters']),'rule_facts':facts})
    # No runtime rule or branch is removed. Summary fields repeat branch metadata.
    for model in obs.get('character_models',{}).values():
        for skill in model.get('skills',[]):
            if skill.get('event_branches'):
                for key in ('activation_type','timing','optional','priority'):skill.pop(key,None)
    for p in obs.get('players',{}).values():
        if 'skills' in p:
            p['skill_ids']=[s['skill_id'] for s in p.pop('skills')]
        for zone in ('hand','equipment','judge'):
            if zone in p:p[zone]=[c['uid'] for c in p[zone]]
    return {'schema_version':'agent-context/2.0','observation':obs,
            'fact_tables':{'players':players,'cards':cards,
                           'living_chained_players':[pid for pid,p in observation.get('players',{}).items() if p['alive'] and p['chained']]},
            'candidate_fact_defaults':deepcopy(FACT_DEFAULTS),'card_rules':deepcopy(card_rules),'legal_candidates':rows}

def expand_rule_facts(packet,candidate):
    facts=deepcopy(packet['candidate_fact_defaults'])
    facts.update(deepcopy(candidate['rule_facts']))
    tables=packet['fact_tables']
    facts['targets']=[deepcopy(tables['players'][p]) if isinstance(p,str) else p for p in facts['targets']]
    facts['selected_cards']=[{k:deepcopy(v) for k,v in tables['cards'][c['card_ref']].items() if k!='printed'}
                             if set(c)=={'card_ref'} else c for c in facts['selected_cards']]
    facts['living_chained_players']=deepcopy(tables['living_chained_players'])
    return facts
