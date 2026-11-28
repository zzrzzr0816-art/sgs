"""Generic resource-threshold modes and public rhythm state machines."""
from .core import RuleError
from .active_mechanisms import category
from .advanced_mechanisms import choose,mode_key


def state(w,owner,sid,key):return w.players[owner].character.skill_state[sid][key]


def options(w,owner,sid,program):
    spec=program.get('resource_modes');rhythm=program.get('rhythm_transfer')
    if spec:
        x=max(spec['minimum_x'],w.players[owner].character.marks.get(spec['resource'],0));result=[]
        for pid,p in w.players.items():
            if not p.alive:continue
            hand=len(w.cards_in(pid,'手牌'))
            for mode in spec['modes']:
                if w.usage_counter.get(mode_key(w,owner,sid,mode),0)>=spec['limit']:continue
                if mode=='DAMAGE' and hand>x:result.append({'target':pid,'reward':{'mode':mode}})
                if mode=='DISCARD' and hand<x:
                    own=w.cards_in_zones(owner,spec['discard_zones']);other=w.cards_in_zones(pid,spec['discard_zones'])
                    if own and other and (pid!=owner or len(own)>=2):result.append({'target':pid,'reward':{'mode':mode}})
        return result
    if rhythm:
        current=state(w,owner,sid,rhythm['state_key'])
        return [{'target':p} for p,q in w.players.items() if p!=owner and q.alive and
            w.cards_in(p if current==rhythm['states'][0] else owner,'手牌')]
    return None


def resolve_mode(runtime,w,ctx,sid,effect):
    program=runtime.installed[(ctx['owner'],sid)]['program'];spec=program['resource_modes']
    owner=ctx['owner'];target=ctx['args']['target'];reward=ctx['args'].get('reward')
    if {'target':target,'reward':reward} not in options(w,owner,sid,program):raise RuleError('Invalid resource mode, target, or exhausted mode quota')
    mode=reward['mode'];w.usage_counter[mode_key(w,owner,sid,mode)]=1
    ctx['event'].payload.update(resource_mode=mode,x=max(spec['minimum_x'],w.players[owner].character.marks.get(spec['resource'],0)))
    if mode=='DAMAGE':
        w.damage(owner,target,amount=effect['damage'],nature=effect['nature'],skill=sid)
    else:
        selected=[]
        for player in (owner,target):
            candidates=[u for u in w.cards_in_zones(player,spec['discard_zones']) if u not in [c for p,c in selected]]
            uid=choose(w,ctx,sid,'select_skill_card',choice_owner=player,target=player,candidates=candidates)
            if uid not in candidates:raise RuleError('Each player must select one of their own cards')
            selected.append((player,uid))
        for player,uid in selected:
            if w.locate(uid)[1]==player:w.move_cards([uid],'DISCARD_PILE',reason='discard',actor=player,source_skill=sid)


def first_category(w,e,owner):
    if e.source!=owner or w.phase_state['phase']!='PLAY':return False
    if e.event_type!='CARD_USE' and not (e.event_type=='CARD_RESPONSE' and e.payload.get('operation')=='use_card'):return False
    def cat(event):
        raw=event.payload.get('card_view',{}).get('category')
        return '装备牌' if raw in ('武器','防具','坐骑（+1）','坐骑（-1）','宝物') else raw
    current=cat(e)
    if current is None:return False
    start=max((i for i,x in enumerate(w.events) if x.event_type=='TURN_START'),default=-1)
    for previous in w.events[start+1:]:
        if previous.event_id==e.event_id:break
        if previous.source==owner and 'CARD_USING' in previous.payload.get('timings',[]) and cat(previous)==current:return False
    return True


def flip(w,ctx,sid,effect):
    key=effect['state_key'];states=effect['states'];owner=ctx['owner']
    old=state(w,owner,sid,key);new=states[(states.index(old)+1)%len(states)]
    w.players[owner].character.skill_state[sid][key]=new
    scope=effect.get('quota_scope','PHASE')
    w.usage_counter.pop((owner,sid,scope.lower(),w.turn_state['number'] if scope=='TURN' else w.phase_state['number']),None)
    e=w._new('COUNTER',source=owner,payload={'counter':key,'scope':'MATCH','old':old,'new':new},skill=sid)
    w._stage(e,'COUNTER_CHANGED');w._end(e)


def transfer(runtime,w,ctx,sid):
    program=runtime.installed[(ctx['owner'],sid)]['program'];spec=program['rhythm_transfer']
    owner=ctx['owner'];target=ctx['args']['target'];current=state(w,owner,sid,spec['state_key'])
    donor,recipient=(target,owner) if current==spec['states'][0] else (owner,target)
    candidates=list(w.cards_in(donor,'手牌'))
    if not candidates:raise RuleError('Rhythm transfer requires one donor hand card')
    uid=choose(w,ctx,sid,'transfer_hand_card',choice_owner=donor,target=recipient,candidates=candidates)
    if uid not in candidates:raise RuleError('Donor must select an own hand card')
    ctx['event'].payload.update(rhythm=current,donor=donor,recipient=recipient)
    w.move_cards([uid],'HAND',recipient,reason='give',actor=donor,source_skill=sid)
    if current==spec['states'][0]:
        if len(w.cards_in(target,'手牌'))<=len(w.cards_in(owner,'手牌')):w.draw(target,1)
    elif len(w.cards_in(target,'手牌'))>=len(w.cards_in(owner,'手牌')):
        w.damage(owner,target,amount=1,skill=sid)
