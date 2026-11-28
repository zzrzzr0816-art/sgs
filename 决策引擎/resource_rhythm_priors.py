"""Conditional estimates from resource/rhythm programs and observations only."""
from .play_projection import SkillProjection
from .play_tactics import card_name


def resource_draw(obs,actor,owner,resource,old,new,hand_count,weights):
    if new==old:return 0
    p=SkillProjection(obs,actor,weights)
    p.obs['players'][owner]['hand_count']=hand_count
    p.obs['players'][owner]['marks'][resource]=new
    p.emit('COUNTER_CHANGED',{'source':owner,'target':None,'payload':{'counter':resource,'old':old,'new':new,'scope':'MATCH'}})
    return sum(t['points'] for t in p.terms)


def startup_choice(ctx,row,branch,owner,answer):
    additions=[e for e in branch.get('effects',[]) if e['op']=='RESOURCE_ADD' and isinstance(e['value'],dict)]
    if not additions:return False
    projection=SkillProjection(ctx.obs,ctx.actor,ctx.weights)
    context=projection.context(owner,row['rule_ref'],{'source':owner,'target':None,'payload':{}},answer)
    n=len(answer.get('cards',[]));old_hand=ctx.obs['players'][owner]['hand_count'];points=-n-ctx.reserve_cost({'parameters':{'cards':answer.get('cards',[])}})
    for e in additions:
        amount=projection.value(e['value'],context)
        if not isinstance(amount,(int,float)):return False
        old=ctx.obs['players'][owner]['marks'].get(e['resource'],0)
        points+=resource_draw(ctx.obs,ctx.actor,owner,e['resource'],old,old+amount,old_hand-n,ctx.weights)
    row['terms']=[{'kind':'STARTUP_COST_THEN_ACTUAL_RESOURCE_MATCH_DRAW','points':points}]
    row['unknowns']=['FUTURE_RESOURCE_THRESHOLD_CAN_HELP_OR_HURT']
    return True


def active(ctx,action,program):
    target=action['parameters'].get('target');spec=program.get('resource_modes');rhythm=program.get('rhythm_transfer')
    if program.get('rank_gain'):return ctx.weights['draw'],'HIDDEN_RANDOM_RANK_GAIN_NO_DECK_PEEK'
    if spec:
        mode=action['parameters']['reward']['mode'];resource=spec['resource'];old=ctx.own['marks'].get(resource,0)
        if mode=='DAMAGE':points=ctx.damage(ctx.actor,target)[0];new_hand=ctx.own['hand_count']
        else:
            choices=[ctx.removal(m,False)[0]-(ctx.reserve_cost({'parameters':{'cards':[m['uid']]}}) if m['zone']=='hand' else 0) for m in ctx.removable(ctx.actor)]
            points=max(choices,default=-1)-ctx.relation(target)
            new_hand=ctx.own['hand_count']-1-int(target==ctx.actor)
        if not (mode=='DAMAGE' and target==ctx.actor and ctx.own['hp']<=1):
            points+=resource_draw(ctx.obs,ctx.actor,ctx.actor,resource,old,old+2,new_hand,ctx.weights)
        return points,'RESOURCE_THRESHOLD_MODE_AND_CONDITIONAL_MATCH_DRAW'
    if rhythm:
        current=ctx.own['skill_states'][action['parameters']['skill']][rhythm['state_key']]
        own=ctx.own['hand_count'];other=ctx.obs['players'][target]['hand_count'];rel=ctx.relation(target)
        if current==rhythm['states'][0]:points=1-rel+(rel*ctx.weights['draw'] if other-1<=own+1 else 0)
        else:points=-1+rel+(ctx.damage(ctx.actor,target)[0] if other+1>=own-1 else 0)
        return points,'RHYTHM_TRANSFER_POST_COUNTS_AND_TEAM_NET'
    return None


def transfer_score(ctx,answer,window,event):
    material=ctx.cards.get(answer)
    if not material:return None
    owner=window['skill_owner'];recipient=owner if ctx.actor!=owner else event['target']
    name=card_name(material['card']);points=-1+ctx.relation(recipient)
    if name in ('桃','酒'):points-=ctx.weights['keep_rescue']
    if name=='闪' and sum(card_name(c)=='闪' for c in ctx.own.get('hand',[]))==1:points-=ctx.weights['keep_dodge']
    if name=='桃' and ctx.obs['players'][recipient]['hp']<ctx.obs['players'][recipient]['max_hp']:points+=ctx.relation(recipient)*2
    return points
