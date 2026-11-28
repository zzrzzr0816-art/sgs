"""Parameterized public resources, revealed-hand control and staged damage.

Only execution primitives live here. Character identity and skill constants
belong to reviewed programs. Hidden selections stay opaque at the agent API.
"""
from .core import RuleError


def first_self_target_use(w,e,owner):
    if e.event_type!='CARD_USE' or e.source!=owner:return False
    def targets_self(use):
        category=use.payload.get('card_view',{}).get('category')
        return owner in use.payload.get('targets',[]) or category in ('武器','防具','坐骑（+1）','坐骑（-1）','宝物')
    if not targets_self(e):return False
    start=max((i for i,x in enumerate(w.events) if x.event_type=='TURN_START'),default=-1)
    uses=[x for x in w.events[start+1:] if x.event_type=='CARD_USE' and x.source==owner
          and 'CARD_USING' in x.payload.get('timings',[]) and targets_self(x)]
    return bool(uses and uses[0].event_id==e.event_id)


def reserve_next_bonus(w,ctx,sid,mark):
    owner=ctx['owner'];event=ctx['event'];amount=w.read_mark(owner,sid,mark)
    if not amount:return
    w.write_mark(owner,sid,mark,0)
    event.payload['amount']+=amount
    event.payload.setdefault('consumed_next_damage_bonuses',[]).append(
        {'owner':owner,'skill':sid,'mark':mark,'amount':amount,'turn':w.turn_state['number']})


def finish_damage_bonuses(w,event):
    # Prevention is not damage caused. Return the reserved benefit; nested
    # damage cannot spend it twice while the original event is resolving.
    if not event.cancelled and event.payload.get('final_amount',0)>0:return
    for claim in event.payload.pop('consumed_next_damage_bonuses',[]):
        if claim['turn']==w.turn_state['number'] and w.players[claim['owner']].alive:
            w.write_mark(claim['owner'],claim['skill'],claim['mark'],
                w.read_mark(claim['owner'],claim['skill'],claim['mark'])+claim['amount'])


def resource_add(w,player,name,value,sid):
    old=w.players[player].character.marks.get(name,0);new=old+value
    if type(value) is not int or type(new) is not int or new<0:raise RuleError('Insufficient or invalid public resource')
    if value==0:return
    w.players[player].character.marks[name]=new
    event=w._new('COUNTER',source=player,payload={'counter':name,'scope':'MATCH','old':old,'new':new,'delta':value},skill=sid)
    w._stage(event,'COUNTER_CHANGED');w._end(event)


def mode_key(w,owner,sid,mode):return (owner,sid,mode,'phase',w.phase_state['number'])


def reveal_control_available(w,owner,sid,program):
    spec=program['reveal_control']
    return any(w.usage_counter.get(mode_key(w,owner,sid,m),0)<spec['limit'] for m in spec['modes'])


def choose(w,ctx,sid,kind,choice_owner=None,**request):
    from .standard_runtime import SkillChoiceRequired
    owner=choice_owner or ctx['owner'];event=ctx['event']
    w._stage(event,'CHOICE_WINDOW_OPEN')
    choices=w._skill_choices.get(owner+':'+sid,[])
    if not choices:raise SkillChoiceRequired(owner,sid,event,
        {'type':kind,'skill_owner':ctx['owner'],**request},world=w)
    answer=choices.pop(0)
    w._stage(event,'CHOICE_WINDOW_CLOSE')
    return answer


def reveal_control(runtime,w,ctx,sid):
    owner=ctx['owner'];target=ctx['args']['target'];program=runtime.installed[(owner,sid)]['program']
    for pid in (owner,target):
        event=w._new('CARD_REVEAL',source=pid,payload={'cards':list(w.cards_in(pid,'手牌')),
            'visible_to':list(w.players),'hand_owner':pid,'full_hand':True},skill=sid)
        w._stage(event,'CARD_REVEALED');w._end(event)
    mine=w.cards_in(owner,'手牌');theirs=w.cards_in(target,'手牌')
    own_names={w.effective(u,'name',owner) for u in mine}
    other_names={w.effective(u,'name',target) for u in theirs}
    spec=program['reveal_control'];options=[]
    if w.usage_counter.get(mode_key(w,owner,sid,'COMMON_NAME'),0)<spec['limit']:
        options.extend({'mode':'COMMON_NAME','name':name} for name in sorted(own_names&other_names))
    if w.usage_counter.get(mode_key(w,owner,sid,'OTHER_UNIQUE'),0)<spec['limit']:
        options.extend({'mode':'OTHER_UNIQUE','uid':u} for u in theirs if w.effective(u,'name',target) not in own_names)
    if not options:return
    answer=choose(w,ctx,sid,'revealed_hand_control',options=options,target=target)
    if answer not in options:raise RuleError('Invalid revealed-hand control choice')
    if answer['mode']=='COMMON_NAME':
        removed=[u for pid in (owner,target) for u in w.cards_in(pid,'手牌') if w.effective(u,'name',pid)==answer['name']]
    else:removed=[answer['uid']]
    w.usage_counter[mode_key(w,owner,sid,answer['mode'])]=1
    ctx['event'].payload.update(control_mode=answer['mode'],discarded=removed)
    if removed:w.move_cards(removed,'DISCARD_PILE',reason='discard',actor=owner,source_skill=sid)


def discard_one_each(w,ctx,sid,effect):
    targets=ctx['args']['target'];selected=[];colors=[]
    for target in targets:
        candidates=w.cards_in_zones(target,effect['zones'])
        if not candidates:continue
        uid=choose(w,ctx,sid,'select_skill_card',target=target,candidates=candidates)
        if uid not in candidates:raise RuleError('Discard selection must belong to its declared target')
        selected.append(uid);colors.append(w.effective(uid,'color',target))
    ctx['args']['discard_colors']=colors
    ctx['event'].payload['discarded']=selected
    if selected:w.move_cards(selected,'DISCARD_PILE',reason='discard',actor=ctx['owner'],source_skill=sid)


def optional_same_color(w,ctx,sid,effect):
    colors=ctx['args'].get('discard_colors',[])
    ctx['args']['burn']=False
    if len(colors)!=2 or colors[0]!=colors[1] or colors[0] not in ('red','black'):return
    if w.players[ctx['owner']].character.marks.get(effect['resource'],0)<effect['cost']:return
    answer=choose(w,ctx,sid,'optional_resource_damage',targets=ctx['args']['target'],
                  resource=effect['resource'],cost=effect['cost'])
    if type(answer) is not bool:raise RuleError('Additional damage must be accepted or declined')
    ctx['args']['burn']=answer
    if answer:resource_add(w,ctx['owner'],effect['resource'],-effect['cost'],sid)


def damage_selected(w,ctx,sid,effect):
    targets=ctx['args']['target'];index=effect['index']
    if ctx['args'].get('burn') and index<len(targets) and w.players[targets[index]].alive:
        w.damage(ctx['owner'],targets[index],amount=effect['amount'],nature=effect['nature'],skill=sid)
