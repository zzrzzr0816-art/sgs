"""History/rank dependent transformations. No character-name dispatch."""
from .core import RuleError
from .active_mechanisms import EQUIPMENT_CATEGORIES

def uses(w,owner,scope='TURN',before=None):
    start=max((i for i,e in enumerate(w.events) if e.event_type=='TURN_START'),default=-1) if scope=='TURN' else -1
    result=[]
    for e in w.events[start+1:]:
        if e.event_id==before:break
        if e.source==owner and 'CARD_USING' in e.payload.get('timings',[]):result.append(e)
    return result

def last(w,owner,scope='TURN',before=None):
    rows=uses(w,owner,scope,before)
    return rows[-1].payload.get('card_view',{}) if rows else {}

def categories(w,owner):return {'装备牌' if e.payload.get('card_view',{}).get('category') in EQUIPMENT_CATEGORIES else e.payload.get('card_view',{}).get('category') for e in uses(w,owner)}
def ranks(w,owner):return {e.payload.get('card_view',{}).get('rank') for e in uses(w,owner)}

def eligible_names(w,owner,rule,selected):
    spec=rule.get('history')
    if not spec:return rule['outputs']
    previous=last(w,owner,spec['scope'])
    if not previous:return []
    if spec['kind']=='LAST_CARD':
        if previous.get('name') not in rule['outputs']:return []
        if w.players[owner].character.marks.get(spec['resource'],0)<spec['cost']:return []
        return [previous['name']]
    old=previous.get('rank');rank=w.effective(selected[0],'rank',owner)
    if type(old) is not int or type(rank) is not int:return []
    rhythm=w.players[owner].character.skill_state[spec['skill_id']][spec['state_key']]
    from .card_models import rule_for
    if rhythm==spec['states'][0] and rank>old:
        return [n for n in rule['outputs'] if rule_for(n)['category']=='锦囊牌']
    if rhythm==spec['states'][1] and rank<old:
        return [n for n in rule['outputs'] if rule_for(n)['category']=='基本牌']
    return []

def validate_and_charge(w,owner,sid,rule,selected,name,window):
    if name not in eligible_names(w,owner,rule,selected):raise RuleError('History transformation output, material or resource unavailable')
    if window:
        response=next(r for r in w.response_windows if r.window_id==window)
        if response.operation!='use_card':raise RuleError('This transformation permits use, not play')
    key=(owner,sid,'turn',w.turn_state['number'])
    if w.usage_counter.get(key,0)>=rule['turn_limit']:raise RuleError('Transformation turn quota exhausted')
    w.usage_counter[key]=w.usage_counter.get(key,0)+1
    spec=rule['history']
    if 'resource' in spec:
        from .advanced_mechanisms import resource_add
        resource_add(w,owner,spec['resource'],-spec['cost'],sid)

def equal_rank_in_play(w,event,owner):
    previous=last(w,owner,'MATCH',event.event_id);rank=event.payload.get('card_view',{}).get('rank')
    return event.source==owner and w.phase_state['phase']=='PLAY' and type(rank) is int and rank==previous.get('rank')

def rank_options(w,owner,sid,program):
    spec=program.get('rank_gain')
    if not spec:return None
    used=ranks(w,owner);return [{'reward':{'mode':mode,'rank':n}} for mode in spec['modes']
        if not w.usage_counter.get((owner,sid,mode,'phase',w.phase_state['number']),0)
        for n in range(1,14) if (n in used)==(mode=='USED')]

def gain_rank(w,ctx,sid):
    program=w.standard_runtime.installed[(ctx['owner'],sid)]['program'];owner=ctx['owner'];reward=ctx['args']['reward']
    if {'reward':reward} not in rank_options(w,owner,sid,program):raise RuleError('Rank must match used/unused mode and independent phase quota')
    w.usage_counter[(owner,sid,reward['mode'],'phase',w.phase_state['number'])]=1
    candidates=[u for u in w.zones[('DRAW_PILE',None,None)] if w.cards[u].printed_rank==reward['rank']]
    if candidates:w.move_cards([w.rng.choice(candidates)],'HAND',owner,reason='skill_gain',actor=owner,source_skill=sid)
