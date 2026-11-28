"""Review recorded decisions; findings are signals, not optimality labels."""
import json
from collections import Counter
from pathlib import Path
import sys

def audit(path):
    r=json.loads(path.read_text(encoding='utf8'));signals=[];ally_actions=[]
    decisions=[s for s in r['steps'] if s['driver']=='ALGORITHM']
    empty_turns=[];active=set();skill_count=Counter()
    for s in r['steps']:
        a=s['action'];pid=a['actor'];params=a['parameters'];players=s['observation']['players']
        if a['type'] in ('USE_CARD','USE_SKILL_CARD','USE_WEAPON_CARD','ACTIVATE_SKILL'):active.add(s['turn'])
        if a['type'] in ('ACTIVATE_SKILL','USE_SKILL_CARD'):skill_count[params.get('skill',a['type'])]+=1
        targets=params.get('targets') or []
        if a['type'] in ('USE_CARD','USE_SKILL_CARD','USE_WEAPON_CARD'):
            own=next((c for c in players[pid].get('hand',[]) if c['uid']==params.get('uid')),None)
            name=own['name'] if own else params.get('name',a['type'])
            for target in targets:
                if target!=pid and players[target]['team']==players[pid]['team']:
                    item={'step':s['number'],'turn':s['turn'],'actor':pid,'target':target,'name':name}
                    if name in ('顺手牵羊','过河拆桥'):
                        following=next((x for x in r['steps'] if x['number']>s['number'] and x['turn']==s['turn'] and x['actor']==pid and x['action']['type']=='SELECT_CARD'),None)
                        if following:
                            selected=following['action']['parameters'].get('uid')
                            for zone in ('hand','equipment','judge'):
                                card=next((c for c in players[target].get(zone,[]) if c['uid']==selected),None)
                                if card:item.update(selected_card=card['name'],selected_zone=zone)
                            reused=next((x for x in r['steps'] if x['number']>following['number'] and x['actor']==pid and x['action']['type']=='USE_CARD' and x['action']['parameters'].get('uid')==selected),None)
                            if reused:item['followup_use']={'step':reused['number'],'targets':reused['action']['parameters'].get('targets',[])}
                    ally_actions.append(item)
        if a['type']=='END_PLAY_PHASE':
            if s['turn'] not in active:empty_turns.append(s['turn'])
            if players[pid].get('wine_bonus',0):
                signals.append({'kind':'UNUSED_WINE_AT_END_PLAY','step':s['number'],'turn':s['turn'],'actor':pid})
            legal_active=sum(x['type'] in ('USE_CARD','USE_SKILL_CARD','ACTIVATE_SKILL','USE_WEAPON_CARD') for x in s['legal_actions'])
            if legal_active and s.get('evaluation',{}).get('truncated_candidates'):
                signals.append({'kind':'END_PLAY_WITH_ACTIVE_OPTIONS_AND_TRUNCATION','step':s['number'],'turn':s['turn'],'actor':pid,'active_options':legal_active})
    check=json.loads(path.with_name('验收.json').read_text(encoding='utf8'))
    result={'seed':r['seed'],'status':r['status'],'winner':r['match']['winner'],'turns':r['turns'],
        'summary':r['summary'],'wall_seconds':r['wall_seconds'],'validation':check,
        'turns_without_active_action':empty_turns,'skill_action_counts':dict(skill_count),
        'targeted_ally_actions':ally_actions,'review_signals':signals,
        'unsearched_same_family_combinations':sum(s['evaluation']['unevaluated_candidates'] for s in decisions),
        'unfinished_rollouts':sum(s['evaluation']['unfinished_rollout_count'] for s in decisions)}
    path.with_name('问题筛查.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    return result

def main():
    results=[audit(Path(p)) for p in sys.argv[1:]]
    print(json.dumps(results,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
