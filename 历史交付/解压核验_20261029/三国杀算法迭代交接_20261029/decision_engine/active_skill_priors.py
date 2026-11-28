"""Conditional, observation-only priors for generic advanced active mechanisms."""
from world_model.action_context import skill_model
from .play_tactics import Tactics

def extend_active_priors(obs,actions,rows,weights):
    ctx=Tactics(obs,actions,weights)
    for action,row in zip(actions,rows):
        if action['type']=='USE_CARD' and row.get('score') is not None:
            from .field_conversion_pressure import equipment_fuel_risk
            risk,details=equipment_fuel_risk(obs,action)
            if risk:
                row['terms'].append({'kind':'HOSTILE_FIELD_MATERIAL_OPPORTUNITY','points':-risk,'sources':details})
                row['score']-=risk
                row['unknowns'].append('OPPONENT_CAN_REPLAN_FIELD_COST_SKILL_NOT_FORCED')
        model=skill_model(obs,action['parameters'].get('skill'))
        if not model:continue
        program=model.get('executable_ir',{})
        from .support_priors import active as support_active
        support=support_active(ctx,action,program)
        if support is not None:
            points,kind=support
            row.update(status='ASSESSED',score=points,terms=[{'kind':kind,'points':points}],unknowns=['CHILD_CHOICE_AND_TRIGGER_REPLAN'])
            continue
        if program.get('hand_offer'):
            target=action['parameters']['target'];gain=1-ctx.relation(target)
            attack=ctx.damage(ctx.actor,target,'NORMAL',1+ctx.own.get('wine_bonus',0),True)[0]
            in_range=obs['distances'][ctx.actor][target]<=ctx.own['rules']['attack_range']
            points=min(gain,attack) if in_range else gain
            row.update(status='ASSESSED',score=points,terms=[{'kind':'REVEALED_CARD_OR_TARGET_CHOSEN_SLASH','points':points}],unknowns=['TARGET_CHOOSES_BRANCH_AFTER_REVEAL'])
            continue
        if program.get('escalating_discard'):
            selected=action['parameters']['cards'];target=action['parameters']['target'];spec=program['escalating_discard']
            cost=sum(ctx.removal(ctx.cards[u],False)[0] for u in selected)-ctx.reserve_cost(action)
            n=min(len(selected),max(0,obs['players'][target]['hand_count']+len(obs['players'][target]['equipment'])-(len(selected) if target==ctx.actor else 0)))
            points=cost-ctx.relation(target)*n
            visible=ctx.removable(target);ranks=[m['card'].get('rank') for m in visible if m['uid'] not in selected and m['zone'] in ('hand','equipment')]
            cost_rank=sum(ctx.cards[u]['card']['rank'] for u in selected)
            known=sorted((r for r in ranks if type(r) is int),reverse=True)[:n]
            if len(known)==n and n and sum(known)>=cost_rank:points+=ctx.damage(ctx.actor,target,spec['nature'],spec['damage'])[0]
            row.update(status='ASSESSED',score=points,terms=[{'kind':'ESCALATING_COST_VISIBLE_DISCARD_AND_CONDITIONAL_DAMAGE','points':points}],unknowns=['HIDDEN_TARGET_RANKS_NOT_GUESSED','LOST_CARD_TRIGGERED_SKILLS'])
            continue
        if program.get('resource_modes') or program.get('rhythm_transfer') or program.get('rank_gain'):
            from .resource_rhythm_priors import active
            points,kind=active(ctx,action,program)
            row.update(status='ASSESSED',score=points,terms=[{'kind':kind,'points':points}],
                unknowns=['ACTUAL_DONOR_OR_DISCARD_CHOICE','SKILL_DAMAGE_AND_COUNTERATTACK','RESOURCE_CHANGE_IS_NOT_INTRINSIC_PROFIT'])
        elif program.get('reveal_control'):
            from .advanced_decisions import control_values,unknown_control_prior
            target=action['parameters']['target'];values=control_values(ctx,target,program,model['skill_id'])
            points=max((v for _,v in values),default=-.1) if values is not None else unknown_control_prior(ctx,target,program,model['skill_id'])
            row.update(status='ASSESSED',score=points,
                terms=[{'kind':'REVEAL_THEN_CHOOSE_BEST_AVAILABLE_MODE','points':points}],
                unknowns=['UNKNOWN_HAND_BEFORE_ACTUAL_REVEAL','LOST_CARD_TRIGGERED_SKILLS'] if values is None else ['LOST_CARD_TRIGGERED_SKILLS'])
        elif any(e['op']=='DISCARD_ONE_EACH' for e in program.get('effects',[])):
            targets=action['parameters']['target'];points=-.9
            for pid in targets:
                choices=[-ctx.relation(pid)] if obs['players'][pid]['hand_count'] else []
                choices += [ctx.removal({'owner':pid,'zone':'equipment','card':c.get('effective',c),'uid':c['uid']},False)[0] for c in obs['players'][pid]['equipment']]
                points+=max(choices,default=0)
            conditional=sum(ctx.damage(ctx.actor,p,'FIRE')[0] for p in targets)-.9
            if len(targets)==2:points+=max(0,conditional)*.25
            row.update(status='ASSESSED',score=points,
                terms=[{'kind':'RESOURCE_COST_DISCARDS_AND_CONDITIONAL_FIRE','points':points}],
                unknowns=['ACTUAL_DISCARDS_AND_COLORS','OPTIONAL_FIRE_REPLAN','SKILL_DAMAGE_AND_COUNTERATTACK'])
        elif any(e['op']=='FIND_GAIN' for e in program.get('effects',[])):
            # A named deck gain is not an observed top-deck prediction.
            names={c.get('effective',c)['name'] for c in ctx.own.get('hand',[])}
            quota=ctx.own['rules']['slash_limit'];phase=obs['phase']['number']
            used=next((r['value'] for r in obs['usage_counters'] if r['key']==[ctx.actor,'slash','phase',phase]),0)
            need=not names.intersection({'杀','火杀','雷杀'}) and (quota is None or used<quota)
            points=.9+(1.4 if need else 0)-len(action['parameters'].get('cards',[]))-ctx.reserve_cost(action)
            row.update(status='ASSESSED',score=points,
                terms=[{'kind':'NAMED_GAIN_WITH_MATERIAL_AND_RESERVE_COST','points':points}],unknowns=['MATCHING_DECK_CARD_AVAILABILITY','FUTURE_TARGET_AND_RESPONSE'])
        elif program.get('field_virtual'):
            uid=action['parameters']['cards'][0];material=ctx.cards.get(uid)
            if material is None:continue
            removal,_,unknown=ctx.removal(material,False)
            reward=action['parameters']['reward'];target=reward['targets'][0]
            if reward['name']=='杀':
                amount=1+ctx.own.get('wine_bonus',0)+sum(m['value'] for m in obs.get('rule_modifiers',[])
                    if m['rule']=='damage_received_bonus' and m['affected_player']==target)
                points,_,risks=ctx.damage(ctx.actor,target,'NORMAL',amount,True)
            else:
                points=.5 if any(a['parameters'].get('reward',{}).get('name')=='杀' for a in actions) else -1
                risks=['SELF_TARGET_RECEIVES_TURN_DAMAGE_BONUS','NEXT_ATTACK_REQUIRES_REVALIDATION']
            row.update(status='ASSESSED',score=removal+points,
                terms=[{'kind':'FIELD_COST_AND_CONDITIONAL_VIRTUAL_USE','points':removal+points}],
                unknowns=sorted(set(unknown+risks+['ROUND_DAMAGE_QUOTA_RECHECK','POST_USE_TARGET_VULNERABILITY','RESPONSES'])))
        elif any(e['op']=='SIMULTANEOUS_REVEAL_UNTIL_CATEGORY_MATCH' for e in program.get('effects',[])):
            target=action['parameters']['target'];count=obs['players'][target]['hand_count']
            points=-ctx.relation(target)*max(0,count-1)*.75
            row.update(status='ASSESSED',score=points,
                terms=[{'kind':'SIMULTANEOUS_REVEAL_CONDITIONAL_CONTROL','points':points}],
                unknowns=['OPPONENT_COMMITTED_CATEGORY','REPEATED_REVEAL_STOP','UNREVEALED_NONBASIC_NOT_KNOWN'])
