"""Recipient-aware transfer candidates from runtime IR, never character names."""
from .simulation_copy import simulation_world


def matches(w,uid,owner,selector):
    view=w.card_view(uid,owner)
    return (not selector.get('names') or view['name'] in selector['names']) and all(
        not selector.get(k) or view[k]==selector[k] for k in ('color','suit'))


def need_value(w,recipient,uid,incoming=()):
    template=w.templates[w.players[recipient].character.template_id]
    best=0.0
    for skill in template['skills']:
        if not w.standard_runtime.enabled(w,recipient,skill['skill_id']):continue
        for need in skill.get('card_needs',{}).get('requirements',[]):
            role=need['role'];selector=need['selector']
            if role=='EQUIPMENT_SYNERGY' and need.get('benefit')=='SLASH_QUOTA_UNBOUNDED' and matches(w,uid,recipient,selector):
                source=w.locate(uid)[1]
                if source not in w.players or w.players[source].team!=w.players[recipient].team:continue
                if w.weapon_name(recipient)=='诸葛连弩' or w._numeric_rule('slash_limit',1,recipient) is None:continue
                materials=set(w.cards_in(recipient,'手牌'))|set(incoming)
                attacks=sum(w.effective(u,'name',recipient) in ('杀','火杀','雷杀') for u in materials if u!=uid)
                for (owner,sid),data in w.standard_runtime.installed.items():
                    conversion=data['program'].get('conversion')
                    if owner==recipient and conversion and w.standard_runtime.enabled(w,owner,sid) and any(n in ('杀','火杀','雷杀') for n in conversion['outputs']):
                        selector=dict(conversion)
                        if conversion.get('name_map'):selector['names']=list(conversion['name_map'])
                        attacks=max(attacks,sum(matches(w,u,recipient,selector) for u in materials if u!=uid)//conversion['count'])
                if attacks>=2:best=max(best,1.0)
                continue
            if role not in ('CONVERSION_MATERIAL','TRIGGER_CARD','TRIGGER_SELECTION','SKILL_PAYOFF_RESOURCE','JUDGMENT_REPLACEMENT','ACTIVE_SELECTION'):continue
            if role=='TRIGGER_CARD' and need.get('event_actor_role')!='SELF_SOURCE':continue
            if not any(selector.get(k) for k in ('names','color','suit')):continue
            if matches(w,uid,recipient,selector):best=max(best,1.0)
    return best


def structural_gain(w,actor,recipient,cards):
    """Opening previously prohibited targets must come from executable queries."""
    before=set(w.standard_runtime.query(w,'prohibited_names',recipient,[]))
    if not before:return 0.0
    trial=simulation_world(w)
    trial.command('move_cards',uids=cards,zone='HAND',owner=recipient,actor=actor,reason='transfer_projection')
    after=set(trial.standard_runtime.query(trial,'prohibited_names',recipient,[]))
    available={w.effective(u,'name',actor) for u in w.cards_in(actor,'手牌') if u not in cards}
    return 4.0*len((before-after)&available)


def transfer_hint(w,actor,recipient,cards):
    if w.players[actor].team==w.players[recipient].team:
        return sum(need_value(w,recipient,u,cards) for u in cards)
    return structural_gain(w,actor,recipient,cards)


def active_transfer_options(w,actor):
    hand=w.cards_in(actor,'手牌');options={}
    for (owner,sid),data in w.standard_runtime.installed.items():
        program=data['program']
        if owner!=actor or not program.get('active') or not w.standard_runtime.enabled(w,actor,sid):continue
        if not any(e['op']=='TRANSFER_SELECTED' for e in program.get('effects',[])):continue
        variants=[]
        # Reserve one Dodge and one Nullification as a candidate, not a rule.
        reserve=set()
        for name in ('闪','无懈可击'):
            uid=next((u for u in hand if w.effective(u,'name',actor)==name),None)
            if uid:reserve.add(uid)
        for target,p in w.players.items():
            if target==actor or not p.alive:continue
            if p.team==w.players[actor].team:
                needed=[u for u in hand if need_value(w,target,u)>0]
                needed += [u for u in hand if u not in needed and need_value(w,target,u,needed)>0]
                plans=[needed,[u for u in needed if u not in reserve],
                       [u for u in hand if u not in reserve and w.effective(u,'name',actor) not in ('桃','酒')]]
            else:
                cheap=sorted(hand,key=lambda u:(need_value(w,target,u)>0,w.effective(u,'name',actor) in ('闪','桃','无懈可击')))
                plans=[[u] for u in cheap[:2] if structural_gain(w,actor,target,[u])>0]
            for cards in plans:
                item={'cards':cards,'target':target}
                if cards and item not in variants:variants.append(item)
        # No all-subsets explosion; legality is still checked by the world.
        options[sid]=variants
    return options
