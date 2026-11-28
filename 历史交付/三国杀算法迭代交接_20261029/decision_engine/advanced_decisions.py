"""Observation-only evaluation for revealed-hand control and staged skills."""
from .play_tactics import card_name


def known_hand(obs,player):
    if 'hand' in obs['players'][player]:return obs['players'][player]['hand']
    cards={}
    for event in obs.get('public_history',[]):
        data=event.get('data',{})
        if event['event_type']=='CARD_REVEAL' and data.get('hand_owner')==player:
            if data.get('full_hand'):cards={}
            cards.update({c['uid']:c for c in data.get('cards',[])})
        elif event['event_type']=='CARD_MOVE':
            lost=any(o['zone']=='HAND' and o['owner']==player for o in data.get('from_counts',[]))
            dest=data.get('to',[]);gained=len(dest)>1 and dest[:2]==['HAND',player]
            if lost:
                if not data.get('cards'):cards={};continue
                for c in data['cards']:cards.pop(c['uid'],None)
            if gained:
                cards.update({c['uid']:c for c in data.get('cards',[])})
    return list(cards.values()) if len(cards)==obs['players'][player]['hand_count'] else None


def control_values(ctx,target,program,sid):
    own=ctx.own.get('hand',[]);other=known_hand(ctx.obs,target)
    if other is None:return None
    names={card_name(c) for c in own};other_names={card_name(c) for c in other};values=[]
    spec=program['reveal_control'];phase=ctx.obs['phase']['number']
    def available(mode):
        return not any(r['key']==[ctx.actor,sid,mode,'phase',phase] and r['value']>=spec['limit'] for r in ctx.obs['usage_counters'])
    def loss(pid,c):
        amount=ctx.removal({'owner':pid,'zone':'hand','card':c.get('effective',c),'uid':c['uid']},False)[0]
        if pid==ctx.actor:
            n=card_name(c)
            if n in ('桃','酒'):amount-=ctx.weights['keep_rescue']
            if n=='闪' and sum(card_name(u)=='闪' for u in own)==1:amount-=ctx.weights['keep_dodge']
        return amount
    if available('COMMON_NAME'):
        for name in names&other_names:
            points=sum(loss(pid,c) for pid,hand in [(ctx.actor,own),(target,other)] for c in hand if card_name(c)==name)
            values.append(({'mode':'COMMON_NAME','name':name},points))
    if available('OTHER_UNIQUE'):
        values.extend(({'mode':'OTHER_UNIQUE','uid':c['uid']},loss(target,c)) for c in other if card_name(c) not in names)
    return values


def unknown_control_prior(ctx,target,program,sid):
    spec=program['reveal_control'];phase=ctx.obs['phase']['number']
    used={r['key'][2] for r in ctx.obs['usage_counters'] if len(r['key'])==5 and r['key'][:2]==[ctx.actor,sid]
          and r['key'][3:]==['phase',phase] and r['value']>=spec['limit']}
    if 'OTHER_UNIQUE' not in used:return -.65*ctx.relation(target)
    if 'COMMON_NAME' in used or not ctx.own.get('hand'):return -.1
    groups={}
    for c in ctx.own['hand']:
        name=card_name(c);cost=1+(ctx.weights['keep_rescue'] if name in ('桃','酒') else 0)
        if name=='闪' and sum(card_name(u)=='闪' for u in ctx.own['hand'])==1:cost+=ctx.weights['keep_dodge']
        groups[name]=groups.get(name,0)+cost
    # Common-name mode pays our entire matching group. Information alone
    # must not masquerade as guaranteed card profit when the hand is unknown.
    return -.35*ctx.relation(target)*ctx.obs['players'][target]['hand_count']-min(groups.values())+.15


def interaction(ctx,action,row,window,event):
    kind=window.get('kind');answer=action['parameters'].get('answer')
    if action['type']!='CHOOSE':return False
    if kind=='revealed_hand_control':
        from world_model.action_context import skill_model
        model=skill_model(ctx.obs,window['skill']);target=event.get('target')
        choices=control_values(ctx,target,model['executable_ir'],window['skill'])
        score=next((points for option,points in choices or [] if option==answer),None)
        if score is None:return False
        row['terms'].append({'kind':'REVEALED_HAND_CONTROL_NET','points':score})
        row['unknowns'].append('LOST_CARD_TRIGGERED_SKILLS')
        return True
    if kind=='select_skill_card':
        if isinstance(answer,dict) and 'hidden_hand' in answer:
            material={'owner':answer['hidden_hand']['owner'],'zone':'hand','uid':None,'card':{'name':'UNKNOWN'}}
        else:material=ctx.cards.get(answer)
        if material is None:return False
        points,_,unknowns=ctx.removal(material,False)
        if material['owner']==ctx.actor and material['zone']=='hand':
            points-=ctx.reserve_cost({'parameters':{'cards':[material['uid']]}})
        from world_model.action_context import skill_model
        model=skill_model(ctx.obs,window.get('skill')) or {};spec=model.get('executable_ir',{}).get('escalating_discard')
        data=event.get('data',{});rank=material['card'].get('rank')
        if spec and data.get('selected_count')==data.get('target_discard_count',0)-1 and not data.get('selected_hidden_count',0) and type(rank) is int:
            if data.get('selected_visible_rank_sum',0)+rank>=data['cost_rank_sum']:
                points+=ctx.damage(ctx.actor,material['owner'],spec['nature'],spec['damage'])[0]
            row['terms'].append({'kind':'PUBLIC_DISCARD_RANK_THRESHOLD_NOT_HIDDEN_HAND_GUESS','points':points})
            return True
        row['terms'].append({'kind':'SKILL_SELECTED_REMOVAL','points':points})
        row['unknowns'].extend(unknowns+['SECOND_DISCARD_COLOR_NOT_GUARANTEED'])
        return True
    if kind=='optional_resource_damage' and answer is True:
        targets=event.get('data',{}).get('targets',[])
        points=sum(ctx.damage(ctx.actor,p,'FIRE')[0] for p in targets if ctx.obs['players'][p]['alive'])-.9
        row['terms'].append({'kind':'OPTIONAL_FIRE_TEAM_NET_AFTER_ACTUAL_DISCARDS','points':points})
        row['unknowns'].append('SKILL_DAMAGE_AND_COUNTERATTACK')
        return True
    return False
