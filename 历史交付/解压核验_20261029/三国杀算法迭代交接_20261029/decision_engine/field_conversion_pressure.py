"""Bounded future pressure derived from installed field-conversion IR.

Evaluated on shared sampled worlds, never an extra read of live enemy hands.
This is a soft estimate of an earned skill opportunity, not a legality rule.
"""
from world_model.active_mechanisms import category,round_budget
EQUIPMENT_VALUE=1.25

def pressure_value(w,team):
    total=0.0
    for (owner,sid),data in w.standard_runtime.installed.items():
        program=data['program'];spec=program.get('field_virtual')
        if not spec or not program.get('round_budget') or not w.standard_runtime.enabled(w,owner,sid):continue
        actor=w.turn_state['actor']
        if actor==owner and w.read_mark(owner,sid,'inactive'):continue
        _,used,limit=round_budget(w,owner,sid,program)
        if actor is not None and w.seat_order.index(owner)<w.seat_order.index(actor):
            used=0;limit=program['round_budget']['base']
        budget=max(0,limit-used)
        if not budget:continue
        own=w.cards_in_zones(owner,['HAND','EQUIPMENT','JUDGE'])
        own_gear=sum(category(w,c,owner)=='装备牌' for c in own)
        terminal_material=any(category(w,c,owner)!='装备牌' for c in own)
        external=[c for pid,p in w.players.items() if p.alive and pid!=owner
            for c in w.cards_in_zones(pid,['EQUIPMENT','JUDGE']) if category(w,c,pid)=='装备牌']
        slash_limit=w._numeric_rule('slash_limit',1,owner)
        normal_left=(budget if slash_limit is None else max(0,slash_limit-(
            w.usage_counter.get((owner,'slash','phase',w.phase_state['number']),0) if actor==owner else 0)))
        wine_left=1 if '酒' in spec['outputs'] and (actor!=owner or not w.usage_counter.get((owner,'wine','turn',w.turn_state['number']),0)) else 0
        external_slots=min(len(external),normal_left+wine_left)
        # Own material bypasses normal quota; an external one does not.
        attacks=min(budget,own_gear+int(terminal_material)+external_slots)
        if not attacks:continue
        victims=[]
        for pid,p in w.players.items():
            if not p.alive or p.team==w.players[owner].team or w.distance(owner,pid)>w.attack_range(owner):continue
            dodge=sum(w.effective(c,'name',pid)=='闪' for c in w.cards_in(pid,'手牌'))
            bonus=w._numeric_rule('damage_received_bonus',0,pid)
            # Dodged virtual Slashes still add vulnerability after use. A defender
            # can preserve dodges for higher later damage; do not treat every hit
            # as certain or assume that every field card bypasses Slash quota.
            unblocked=max(0,attacks-dodge)
            damage=sum(1+bonus+i for i in range(unblocked))
            urgency=1+max(0,2-p.hp)*.25
            victims.append(.35*damage*urgency)
        if not victims:continue
        hostile_fuel=sum(w.players[w.locate(c)[1]].team!=w.players[owner].team for c in external)
        # Paying with hostile equipment both removes that team's installed
        # resource and spares one of the converter's own cards. Discount this
        # future exchange instead of counting only extra attack count.
        resource_pressure=.8*(EQUIPMENT_VALUE+1)*min(hostile_fuel,normal_left+wine_left,budget)
        total+=(1 if w.players[owner].team==team else -1)*(max(victims)+resource_pressure)
    return total


def equipment_fuel_risk(obs,action):
    """Soft marginal risk from public rule programs, shared by both policies.

    A new slot supplies an enemy with our material and saves its own card.
    Immediate attack/recovery routes retain their own positive value; this
    estimate never forbids equipping or reads unknown enemy hand identities.
    """
    actor=obs['viewer'];own=obs['players'][actor];uid=action['parameters'].get('uid')
    card=next((c.get('effective',c) for c in own.get('hand',[]) if c['uid']==uid),None)
    if not card or card['category'] not in ('武器','防具','坐骑（+1）','坐骑（-1）','宝物'):return 0,[]
    if any(c['category']==card['category'] for c in own['equipment']):return 0,[]
    history=obs.get('public_history',[]);round_no=0;start=0;normal_counts={p:0 for p in obs['players']}
    for i,e in enumerate(history):
        if e['event_type']=='TURN_START' and not e.get('data',{}).get('extra'):
            normal_counts[e['source']]+=1
            n=e.get('data',{}).get('round_number',max(normal_counts.values()))
            if n>round_no:round_no=n;start=i
    details=[]
    for pid,p in obs['players'].items():
        if not p['alive'] or p['team']==own['team']:continue
        model=obs['character_models'][p['template_id']]
        for skill in model['skills']:
            if skill['skill_id'] in p['disabled_skills']:continue
            program=skill.get('executable_ir',{});spec=program.get('field_virtual');quota=program.get('round_budget')
            if not spec or not quota:continue
            damage=sum(e.get('data',{}).get('final_amount',0) for e in history[start:]
                if e['event_type']=='DAMAGE' and ((quota.get('damage_dealt') and e['source']==pid) or
                                                 (quota.get('damage_received') and e['target']==pid)))
            limit=min(quota['maximum'],quota['base']+damage)
            used=next((r['value'] for r in obs['usage_counters'] if r['key']==[pid,skill['skill_id'],'round',round_no]),0)
            if normal_counts[pid]>=round_no and obs['turn']['actor']!=pid:used=0;limit=quota['base']
            if used>=limit:continue
            slash=any(n in ('杀','火杀','雷杀') for n in spec['outputs'])
            attack_possible=slash and p['rules']['slash_limit']!=0 and any(
                t['alive'] and t['team']!=p['team'] and obs['distances'].get(pid,{}).get(target,99)<=p['rules']['attack_range']
                for target,t in obs['players'].items())
            if not attack_possible and '酒' not in spec['outputs']:continue
            details.append({'owner':pid,'skill':skill['skill_id'],'remaining_earned_uses':limit-used,
                'points':EQUIPMENT_VALUE+1,'basis':'FIELD_COST_REMOVES_OUR_EQUIPMENT_AND_SAVES_ENEMY_MATERIAL'})
    return max((d['points'] for d in details),default=0),details
