"""Generic field-cost virtual use and committed simultaneous reveal primitives.

Rule parameters live in character IR. No character identity dispatch here.
"""
from .core import RuleError

EQUIPMENT_CATEGORIES={'武器','防具','坐骑（+1）','坐骑（-1）','宝物','装备牌'}

def category(w,uid,owner=None):
    raw=w.effective(uid,'category',owner)
    return '装备牌' if raw in EQUIPMENT_CATEGORIES else raw

def material_pool(w,owner,rule):
    if rule.get('scope')!='SELF_HAND_OR_FIELD':return w.cards_in_zones(owner,rule['zones'])
    return list(w.cards_in(owner,'手牌'))+[uid for pid,p in w.players.items() if p.alive
        for uid in w.cards_in_zones(pid,['EQUIPMENT','JUDGE'])]

def round_info(w):
    number=max((p.normal_turns for p in w.players.values()),default=0)
    start=next((i for i,e in enumerate(w.events) if e.event_type=='TURN_START'
                and e.payload.get('round_number')==number),len(w.events))
    return number,start

def round_budget(w,owner,sid,program):
    number,start=round_info(w);spec=program['round_budget'];damage=0
    for e in w.events[start:]:
        if e.event_type!='DAMAGE' or e.cancelled:continue
        n=e.payload.get('final_amount',0)
        if spec.get('damage_dealt') and e.source==owner:damage+=n
        if spec.get('damage_received') and e.target==owner:damage+=n
    limit=min(spec['maximum'],spec['base']+damage)
    used=w.usage_counter.get((owner,sid,'round',number),0)
    return number,used,limit

def available(w,owner,sid,program):
    _,used,limit=round_budget(w,owner,sid,program)
    return used<limit and not w.read_mark(owner,sid,'inactive')

def active_options(w,owner,program):
    if not program.get('field_virtual'):return None
    rule=program['field_virtual'];outputs=rule['outputs']
    wine_key=(owner,'wine','turn',w.turn_state['number'])
    wine_ok=w.usage_counter.get(wine_key,0)<1
    slash_limit=w._numeric_rule('slash_limit',1,owner)
    slash_used=w.usage_counter.get((owner,'slash','phase',w.phase_state['number']),0)
    slash_quota_ok=slash_limit is None or slash_used<slash_limit
    slash_free=rule.get('own_material_quota_exempt')
    slash_targets=[]
    if slash_quota_ok or slash_free:
        probe=w.virtual_card('杀',[])
        slash_targets=[pid for pid,p in w.players.items()
                       if pid!=owner and p.alive
                       and w.distance(owner,pid)<=w.attack_range(owner)
                       and w.target_allowed(owner,pid,probe)]
    options=[]
    for uid in material_pool(w,owner,program['cards']):
        for name in outputs:
            if name=='酒':
                if wine_ok:
                    options.append({'cards':[uid],'reward':{'name':name,'targets':[owner]}})
            elif name in ('杀','火杀','雷杀'):
                if not slash_quota_ok and not slash_free:
                    continue
                for target in slash_targets:
                    options.append({'cards':[uid],'reward':{'name':name,'targets':[target]}})
            else:
                for target,p in w.players.items():
                    if p.alive and target==owner:
                        options.append({'cards':[uid],'reward':{'name':name,'targets':[target]}})
    return options

def discard_for_virtual(runtime,w,ctx,sid):
    owner=ctx['owner'];program=runtime.installed[(owner,sid)]['program'];rule=program['field_virtual']
    if not available(w,owner,sid,program):raise RuleError('Round skill quota exhausted or inactive')
    cards=ctx['args']['cards'];reward=ctx['args'].get('reward')
    if not isinstance(reward,dict) or reward.get('name') not in rule['outputs']:
        raise RuleError('Virtual skill requires a declared output and targets')
    uid=cards[0];loc=w.locate(uid);kind=category(w,uid,loc[1])
    ctx['args']['discard_kind']=kind
    number,used,limit=round_budget(w,owner,sid,program)
    ctx['event'].payload.update(round_number=number,round_used_before=used,round_limit=limit,
        material_owner=loc[1],material_zone=loc[0],material_category=kind,declared_card=reward)
    w.usage_counter[(owner,sid,'round',number)]=used+1
    w.move_cards(cards,'DISCARD_PILE',reason='discard',actor=owner,source_skill=sid)
    virtual=w.virtual_card(reward['name'],[])
    virtual.update(source_skill=sid,rank_verification='pending')
    old=getattr(w,'_active_skill_use_permission',None)
    w._active_skill_use_permission={'owner':owner,'skill_id':sid,
        'ignore_limit':bool(rule.get('own_material_quota_exempt') and loc[1]==owner)}
    try:ctx['args']['virtual_use_id']=w.use_card(owner,virtual,reward.get('targets',[]))
    finally:w._active_skill_use_permission=old

def after_virtual(runtime,w,ctx,sid):
    program=runtime.installed[(ctx['owner'],sid)]['program'];spec=program['field_virtual']
    use=next(e for e in w.events if e.event_id==ctx['args']['virtual_use_id'])
    for target in dict.fromkeys(use.payload['targets']):
        if w.players[target].alive:w.add_modifier(property='damage_received_bonus',operation='ADD',
            value=spec['target_damage_bonus'],player=target,expires='TURN_END',source_skill=sid)
    if ctx['args']['discard_kind']!='装备牌':w.write_mark(ctx['owner'],sid,'inactive',1)

def reveal_until_match(runtime,w,ctx,sid,effect):
    from .standard_runtime import SkillChoiceRequired
    owner=ctx['owner'];target=ctx['args']['target'];shown={owner:[],target:[]}
    while True:
        pair=[]
        for player in (owner,target):
            candidates=[c for c in w.cards_in(player,'手牌') if c not in shown[player]]
            w._stage(ctx['event'],'CHOICE_WINDOW_OPEN')
            choices=w._skill_choices.get(player+':'+sid,[])
            if not choices:
                raise SkillChoiceRequired(player,sid,ctx['event'],{'type':'commit_reveal_card',
                    'skill_owner':owner,'candidates':candidates},world=w)
            uid=choices.pop(0)
            if uid not in candidates:raise RuleError('Reveal must choose an unshown own hand card')
            pair.append(uid)
            w._stage(ctx['event'],'CHOICE_WINDOW_CLOSE')
        # Publish both only after both choices are committed. The second chooser
        # sees no event or request revealing the first committed card.
        for player,uid in zip((owner,target),pair):
            shown[player].append(uid)
            e=w._new('CARD_REVEAL',source=player,payload={'cards':[uid],
                'visible_to':list(w.players),'hand_owner':player,'simultaneous_group':ctx['event'].event_id},skill=sid)
            w._stage(e,'CARD_REVEALED');w._end(e)
        if category(w,pair[0],owner)==category(w,pair[1],target) or any(
            len(shown[p])==len(w.cards_in(p,'手牌')) for p in (owner,target)):break
    rest=[c for c in w.cards_in(target,'手牌') if c not in shown[target]]
    gain=[c for c in rest if category(w,c,target) not in effect['gain_categories_except']]
    if rest:w.move_cards(rest,'DISCARD_PILE',reason='discard',actor=owner,source_skill=sid)
    gain=[c for c in gain if w.locate(c)[0]=='DISCARD_PILE']
    if gain:w.move_cards(gain,'HAND',owner,reason='skill_gain',actor=owner,source_skill=sid)
    ctx['event'].payload.update(revealed=shown,discarded_unrevealed=rest,gained_nonbasic=gain)
