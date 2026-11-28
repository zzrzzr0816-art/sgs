"""Public hand offers and escalating-cost, rank-comparing discard primitives."""
import itertools
from .core import RuleError
from .advanced_mechanisms import choose
from .active_mechanisms import round_budget

def phase_key(w,owner,sid):return (owner,sid,'cost_uses','phase',w.phase_state['number'])

def options(w,owner,sid,program):
    spec=program.get('escalating_discard')
    if not spec:return None
    n=spec['base']+spec['increment']*w.usage_counter.get(phase_key(w,owner,sid),0)
    return [{'cards':list(cards),'target':pid} for cards in itertools.combinations(w.cards_in_zones(owner,spec['zones']),n)
        for pid,p in w.players.items() if p.alive]

def pay(w,ctx,sid):
    owner=ctx['owner'];program=w.standard_runtime.installed[(owner,sid)]['program'];spec=program['escalating_discard']
    key=phase_key(w,owner,sid);count=w.usage_counter.get(key,0);cards=ctx['args']['cards']
    n=spec['base']+spec['increment']*count
    if len(cards)!=n or len(set(cards))!=n or any(w.locate(u)[1]!=owner or w.locate(u)[0] not in spec['zones'] for u in cards):raise RuleError('Escalating discard requires exact current cost and own materials')
    number,used,limit=round_budget(w,owner,sid,program)
    if used>=limit:raise RuleError('Round damage budget exhausted')
    ranks=[w.effective(u,'rank',owner) for u in cards]
    if any(type(r) is not int for r in ranks):raise RuleError('Physical cost rank must be known')
    ctx['args']['cost_rank_sum']=sum(ranks);ctx['args']['discard_count']=n
    ctx['event'].payload.update(cost_rank_sum=sum(ranks),cost_uses_before=count,round_number=number,round_limit=limit)
    w.usage_counter[key]=count+1;w.usage_counter[(owner,sid,'round',number)]=used+1
    w.move_cards(cards,'DISCARD_PILE',reason='discard',actor=owner,source_skill=sid)

def discard_target(w,ctx,sid):
    owner=ctx['owner'];target=ctx['args']['target'];spec=w.standard_runtime.installed[(owner,sid)]['program']['escalating_discard']
    pool=w.cards_in_zones(target,spec['target_zones']);count=min(len(pool),ctx['args']['discard_count']);selected=[]
    for _ in range(count):
        candidates=[u for u in pool if u not in selected]
        visible=[u for u in selected if target==owner or w.locate(u)[0]=='EQUIPMENT']
        ctx['event'].payload.update(cost_rank_sum=ctx['args']['cost_rank_sum'],target_discard_count=count,
            selected_count=len(selected),selected_visible_rank_sum=sum(w.effective(u,'rank',target) for u in visible),selected_hidden_count=len(selected)-len(visible))
        uid=choose(w,ctx,sid,'select_skill_card',target=target,candidates=candidates)
        if uid not in candidates:raise RuleError('Choose a distinct target card')
        selected.append(uid)
    ranks=[w.effective(u,'rank',target) for u in selected]
    if any(type(r) is not int for r in ranks):raise RuleError('Discarded physical rank must be known')
    ctx['event'].payload.update(target_cards=selected,target_rank_sum=sum(ranks))
    if selected:w.move_cards(selected,'DISCARD_PILE',reason='discard',actor=owner,source_skill=sid)
    if ctx['args']['cost_rank_sum']<=sum(ranks) and w.players[target].alive:
        w.damage(owner,target,amount=spec['damage'],nature=spec['nature'],skill=sid)

def offer(w,ctx,sid):
    owner=ctx['owner'];target=ctx['args']['target'];program=w.standard_runtime.installed[(owner,sid)]['program'];spec=program['hand_offer']
    candidates=w.cards_in_zones(target,spec['zones'])
    uid=choose(w,ctx,sid,'select_skill_card',target=target,candidates=candidates)
    if uid not in candidates:raise RuleError('Reveal an actual target hand card')
    e=w._new('CARD_REVEAL',source=owner,target=target,payload={'cards':[uid],'hand_owner':target,'visible_to':list(w.players)},skill=sid)
    w._stage(e,'CARD_REVEALED');w._end(e)
    # This source exempts the usage limit, not distance or target prohibitions.
    virtual=w.virtual_card('杀',[]);virtual.update(source_skill=sid)
    legal_slash=w.target_allowed(owner,target,virtual) and w.distance(owner,target)<=w.attack_range(owner)
    alternatives=spec['choice'] if legal_slash else ['GIVE']
    choice=choose(w,ctx,sid,'give_revealed_or_slash',choice_owner=target,target=target,card=uid,options=alternatives)
    if choice not in alternatives:raise RuleError('Invalid hand offer alternative')
    if choice=='GIVE':w.move_cards([uid],'HAND',owner,reason='give',actor=target,source_skill=sid)
    else:
        old=getattr(w,'_active_skill_use_permission',None)
        w._active_skill_use_permission={'owner':owner,'skill_id':sid,'ignore_limit':spec['slash_ignore_limit']}
        try:w.use_card(owner,virtual,[target])
        finally:w._active_skill_use_permission=old
