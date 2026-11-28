"""Target-owned equipment/suppression choices and authorized triggered card use."""
from .core import RuleError
from .advanced_mechanisms import choose

def discard_or_suppress(w,ctx,sid,effect):
    target=ctx['event'].target;equipment=w.cards_in_zones(target,effect['zones'])
    choices=['DISABLE']+(['DISCARD_EQUIPMENT'] if equipment else [])
    selected=choose(w,ctx,sid,'equipment_or_disable',choice_owner=target,target=target,options=choices)
    if selected not in choices:raise RuleError('Invalid target-owned equipment/suppression choice')
    if selected=='DISCARD_EQUIPMENT':w.move_cards(equipment,'DISCARD_PILE',reason='discard',actor=target,source_skill=sid)
    else:
        w.add_modifier(property='nonlocked_skills_disabled',value=True,player=target,expires=effect['expires'],source_skill=sid)
        ctx['event'].payload['no_response']=True

def use_virtual(w,ctx,sid,effect):
    target=w.standard_runtime.eval(effect['target'],ctx)
    virtual=w.virtual_card(effect['name'],[]);virtual.update(source_skill=sid)
    if effect.get('ignore_distance'):virtual['distance_unlimited']=True
    if effect.get('ignore_armor'):virtual['ignore_armor']=True
    old=getattr(w,'_active_skill_use_permission',None)
    w._active_skill_use_permission={'owner':ctx['owner'],'skill_id':sid,'authorized_stage':effect['authorized_stage'],
        'ignore_limit':effect['ignore_limit'],'ignore_distance':bool(effect.get('ignore_distance')),
        'ignore_armor':bool(effect.get('ignore_armor'))}
    try:w.use_card(ctx['owner'],virtual,[target])
    finally:w._active_skill_use_permission=old
