"""Player-facing operation surface. Ground truth and administrative commands stay private.

Actions are canonical, revision-bound commands. Optional decisions use deterministic
transaction retries: intermediate frames are projected, never serialized raw to agents.
"""
import copy
import itertools
import hashlib
import json
from .core import RuleError,UnsupportedRule
from .standard_runtime import SkillChoiceRequired
import traceback


def encoded(value): return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def structured_rule_packet(model_root, template_ids):
    """Supplemental code-only rule context; does not grant gameplay capabilities."""
    from .runtime_compiler import load_rule_character
    return {'schema_version': 'structured-rule-packet/1.0',
            'purpose': 'RULE_MODEL_REVIEW_NOT_GAME_ACTION_AUTHORIZATION',
            'character_models': {tid: load_rule_character(model_root, tid)
                                 for tid in dict.fromkeys(template_ids)}}


def fork(world):
    """试执行用的世界副本。

    历史事件（已结算/已取消）与实体牌对象在副本里共享：`Card` 是冻结
    dataclass，已结算事件的后续写入本来就不该发生。每次合法性校验都要
    试执行一个候选动作，全量深拷贝会让“枚举一次合法动作”随对局长度线性
    变慢（实测 2 秒/决策），这里改为只拷贝可变状态。
    """
    from .simulation_copy import CardCatalog, CommandHistory, EventHistory
    result=object.__new__(type(world))
    state={}
    for key,value in world.__dict__.items():
        if key=='_agent_pending':
            continue
        if key=='events':
            state[key]=copy.deepcopy(EventHistory(value))
        elif key=='commands':
            state[key]=CommandHistory(value)
        elif key=='cards':
            state[key]=CardCatalog(value)
        else:
            state[key]=copy.deepcopy(value)
    result.__dict__=state
    result._agent_pending=None
    result._agent_interactive=True
    return result


def hand_visible(world,viewer,owner):
    # 交换双方手牌等事件的 CARD_MOVE 目标为 ('HAND', None, None)，没有单一持有者。
    if owner not in world.players:return False
    return viewer==owner or (world.PROFILE.get('teammate_hand_visibility',True) and world.players[viewer].team==world.players[owner].team)


def public_turn_marks(world):
    """只公开程序声明为 public_turn_marks 的回合标记；(player, skill, mark) 三元键。"""
    marks=[]
    for key,value in world.turn_marks.items():
        if len(key)!=3 or not isinstance(value,(int,float,bool)):continue
        program=world.standard_runtime.installed.get((key[0],key[1]),{}).get('program',{})
        if key[2] not in program.get('public_turn_marks',[]):continue
        marks.append({'player':key[0],'skill':key[1],'mark':key[2],
                      'value':value,'expires':'TURN_END'})
    return marks


def card_ref(world,viewer,uid):
    zone,owner,_=world.locate(uid)
    if zone=='HAND' and not hand_visible(world,viewer,owner):
        return {'hidden_hand':{'owner':owner,'index':world.cards_in(owner,'手牌').index(uid)}}
    return uid


def resolve_refs(world,value,mapping=None):
    if mapping and encoded(value) in mapping: return mapping[encoded(value)]
    if isinstance(value,dict):
        if set(value)=={'hidden_hand'}:
            ref=value['hidden_hand']; cards=world.cards_in(ref['owner'],'手牌')
            if not isinstance(ref['index'],int) or not 0<=ref['index']<len(cards): raise RuleError('Stale hand position')
            return cards[ref['index']]
        return {k:resolve_refs(world,v,mapping) for k,v in value.items()}
    if isinstance(value,list): return [resolve_refs(world,v,mapping) for v in value]
    return value


def card_view(world,uid,owner=None):
    c=world.cards[uid]
    result={'uid':uid,'name':c.printed_name,'suit':c.printed_suit,'rank':c.printed_rank,'category':c.category}
    if owner: result['effective']=world.card_view(uid,owner)
    return result


def public_event(world,event,viewer):
    # Deliberately allow-list: never forward original/payload/trigger requests wholesale.
    result={k:getattr(event,k) for k in ('event_id','event_type','source','target','parent_event','stage','status','cancelled','skill')}
    p=event.payload
    if event.event_type=='JUDGMENT':result['data_context']={'purpose':copy.deepcopy(p.get('purpose',{'kind':'UNSPECIFIED'}))}
    fields=('phase','round_number','extra','count','reason','amount','nature','actual_amount','final_amount','damage_bonus','bonus','no_dodge','no_response','delta','actual_delta','winner',
            'cost_rank_sum','target_discard_count','selected_count','selected_visible_rank_sum','selected_hidden_count',
            'counter','scope','old','new','targets','current_target','operation','responds_to','window_id','requested')
    result['data']={k:copy.deepcopy(p[k]) for k in fields if k in p and not isinstance(p[k],(dict,list))}
    if 'targets' in p: result['data']['targets']=list(p['targets'])
    if event.event_type=='SEAT_SWAP':
        result['data'].update(before=list(p['before']),after=list(p['after']))
    if event.event_type in ('CARD_USE','CARD_RESPONSE','CARD_PLAY','DELAYED_TRICK'):
        for key in ('name','card_view','usage_rule'):
            if key in p: result['data'][key]=copy.deepcopy(p[key])
        if event.card: result['data']['card']=card_view(world,event.card)
        if p.get('subcards'): result['data']['subcards']=[card_view(world,c) for c in p['subcards']]
        if event.event_type=='CARD_RESPONSE':
            window=next((r for r in world.response_windows if r.window_id==p.get('window_id')),None)
            if window:result['data']['requested_response']=window.requested_response
            result['data']['responded']=bool(p.get('name') or p.get('card_view'))
    if event.event_type in ('CARD_REVEAL','PRIVATE_VIEW') and viewer in p.get('visible_to',[]):
        result['data']['cards']=[card_view(world,c) for c in p.get('cards',[])]
        if event.event_type=='CARD_REVEAL':
            result['data']['hand_owner']=p.get('hand_owner',event.source)
            if p.get('full_hand'):result['data']['full_hand']=True
    if event.event_type=='JUDGMENT' and 'JUDGMENT_REVEAL' in p.get('timings',[]) and p.get('card'):
        result['data']['card']=card_view(world,p['card'])
        if p.get('revealed_card'): result['data']['revealed_card']=card_view(world,p['revealed_card'])
        if 'revealed_attributes' in p: result['data']['revealed_attributes']=copy.deepcopy(p['revealed_attributes'])
        result['data']['current_card_effective']=copy.deepcopy(p['final_attributes']) if 'final_attributes' in p else {
            prop:world.effective(p['card'],prop,event.target,'judgment') for prop in ('name','suit','rank','color','category')}
        result['data']['replacement_events']=list(p.get('replacements',[]))
        if 'result' in p: result['data']['result']=copy.deepcopy(p['result'])
    if event.event_type=='CARD_REPLACEMENT' and p.get('applied'):
        result['data'].update({k:copy.deepcopy(p[k]) for k in
            ('context','judgment_event','old_card','new_card','before','after','old_destination','new_destination','applied')})
    if event.event_type=='CARD_MOVE':
        dest=p['to']; result['data']['to']=list(dest)
        result['data']['card_count']=len(p['cards'])
        counts={}
        for origin in p['from'].values():
            key=tuple(origin);counts[key]=counts.get(key,0)+1
        result['data']['from_counts']=[{'zone':k[0],'owner':k[1],'count':n} for k,n in counts.items()]
        visible=dest[0] in ('DISCARD_PILE','EQUIPMENT','JUDGE','TABLE','OUT_OF_GAME') or (
            dest[0]=='HAND' and hand_visible(world,viewer,dest[1])) or p.get('reason')=='harvest'
        if visible: result['data']['cards']=[card_view(world,c) for c in p['cards']]
    if event.event_type=='PINDIAN' and 'PINDIAN_REVEAL' in p.get('timings',[]):
        for key in ('subtype','participants','ranks_by_player','winner','non_winners'):
            if key in p:result['data'][key]=copy.deepcopy(p[key])
        submitted=p.get('submitted_cards',p.get('cards',{}))
        if isinstance(submitted,dict):result['data']['submitted_cards']={pid:card_view(world,uid) for pid,uid in submitted.items()}
        elif isinstance(submitted,list):result['data']['submitted_cards']=[card_view(world,uid) for uid in submitted]
        result['data']['cards']=[card_view(world,uid) for uid in p.get('cards',[])]
    if event.event_type in ('SHUFFLE','PRIVATE_VIEW') and viewer not in p.get('visible_to',[]):
        return None if event.event_type=='PRIVATE_VIEW' else result
    return result


def observe(world,viewer,ignore_pending=False):
    from .zone_policy import ZONE_POLICY
    from .skill_branches import RESOLUTION_FLOWS
    if viewer not in world.players: raise RuleError('Unknown observer')
    pending=world._agent_pending
    if pending and not ignore_pending:
        result=copy.deepcopy(pending['frames'][viewer])
        result['decision_window']={'owner':pending['owner'],'event_id':pending['event_id'],'stage':pending['stage']}
        if viewer==pending['owner']:
            result['decision_window'].update(skill=pending['skill'],kind=pending['kind'],skill_owner=pending['skill_owner'])
        result['revision']=len(world.commands)
        return result
    players={}
    for pid,p in world.players.items():
        template=world.templates[p.character.template_id]
        player={k:getattr(p,k) for k in ('player_id','team','hp','max_hp','armor','alive','chained','face_up','wine_bonus')}
        player.update(seat=world.seat_order.index(pid)+1,template_id=p.character.template_id,
            skill_states={sid:{key:copy.deepcopy(p.character.skill_state.get(sid,{}).get(key)) for key in data['program']['public_states']}
                for (owner,sid),data in world.standard_runtime.installed.items() if owner==pid and data['program'].get('public_states')},
            gender=world.gender_of(pid),faction=template['base_state']['faction'],
            skills=[{k:copy.deepcopy(s[k]) for k in ('skill_id','name','skill_class','activation_type','timing') if k in s} for s in template['skills']],
            disabled_skills=sorted(set(p.character.disabled_skills)|{s['skill_id'] for s in world.templates[p.character.template_id]['skills'] if p.alive and not world.standard_runtime.enabled(world,pid,s['skill_id'])}),acquired_skills=list(p.character.acquired_skills),
            # Current mark contract contains public scalar resources. Unknown compound state is private.
            marks={k:v for k,v in p.character.marks.items() if isinstance(v,(int,float,bool))},
            hand_count=len(world.cards_in(pid,'手牌')),
            equipment=[card_view(world,c,pid) for c in world.cards_in(pid,'装备区的牌')],
            judge=[card_view(world,c,pid) for c in world.cards_in(pid,'判定区的牌')])
        player['skills'].extend({'skill_id':sid,'name':data['name'],'skill_class':data.get('skill_class'),'activation_type':data['activation_type'],'timing':data['timing']} for (owner,sid),data in world.standard_runtime.installed.items() if owner==pid and sid in p.character.acquired_skills and not any(s['skill_id']==sid for s in player['skills']))
        if hand_visible(world,viewer,pid): player['hand']=[card_view(world,c,pid) for c in world.cards_in(pid,'手牌')]
        player['rules']={'attack_range':world.attack_range(pid) if p.alive else None,
                         'hand_limit':world.hand_limit(pid),'slash_limit':world._numeric_rule('slash_limit',1,pid)}
        players[pid]=player
    history=[v for e in world.events if (v:=public_event(world,e,viewer)) is not None]
    active_windows=[]
    for response in world.response_windows:
        if response.result is None:
            active_windows.append({'window_id':response.window_id,'source_event':response.source_event,
                'responder':response.responder,'requested_response':response.requested_response,
                'operation':response.operation,'remaining_required':response.remaining_required,'allow_pass':response.allow_pass})
    team=world.players[viewer].team
    allies=[pid for pid,p in world.players.items() if p.team==team and pid!=viewer]
    enemies=[pid for pid,p in world.players.items() if p.team!=team]
    identity={'player_id':viewer,'seat':world.seat_order.index(viewer)+1,'team_id':team,
              'teammates':allies,'enemies':enemies,
              'living_teammates':[p for p in allies if world.players[p].alive],
              'living_enemies':[p for p in enemies if world.players[p].alive]}
    layout=[{'seat':i+1,'player_id':pid,'team_id':world.players[pid].team,
             'template_id':world.players[pid].character.template_id,'alive':world.players[pid].alive,
             'relation':'SELF' if pid==viewer else 'TEAMMATE' if pid in allies else 'ENEMY'}
            for i,pid in enumerate(world.seat_order)]
    return {'schema_version':'observable/1.0','viewer':viewer,'revision':len(world.commands),
        'zone_policy':copy.deepcopy(ZONE_POLICY),
        'resolution_flows':copy.deepcopy(RESOLUTION_FLOWS),
        'identity':identity,'seat_layout':layout,
        'turn_order':{'seat_numbers':[1,2,3,4],'occupants':list(world.seat_order),
                      'current_actor':world.turn_state['actor'],
                      'next_actor':world.next_player(world.turn_state['actor']) if world.turn_state['actor'] else None,
                      'identity_changes_on_swap':False,'team_changes_on_swap':False},
        'distances':{a:{b:world.distance(a,b) for b,p in world.players.items() if p.alive and b!=a}
                     for a,p in world.players.items() if p.alive},
        'chain_rules':{'natures':['FIRE','THUNDER'],'requires_direct_target_chained':True,
                       'order':'DIRECT_TARGET_THEN_LIVING_CHAINED_SOURCE_THEN_COUNTERCLOCKWISE',
                       'counterclockwise_seat_order':list(world.seat_order),
                       'living_chained_players':[pid for pid in world.seat_order if world.players[pid].alive and world.players[pid].chained]},
        'players':players,'seat_order':list(world.seat_order),'match':copy.deepcopy(world.match_state),
        'character_models':{tid:{'template_id':tid,'base_state':copy.deepcopy(t['base_state']),
                               'skills':copy.deepcopy(t['skills'])} for tid,t in world.templates.items()
                            if tid in {p.character.template_id for p in world.players.values()}},
        'turn':copy.deepcopy(world.turn_state),'phase':copy.deepcopy(world.phase_state),
        'extra_turn_queue':copy.deepcopy(world.extra_turn_queue),
        'conditional_card_rules':[{'rule':m.property,'value':copy.deepcopy(m.value),'affected_player':m.player,'expires':m.expires,'source_skill':m.source_skill}
            for m in world.modifiers if m.card is None and m.property in ('card_use_overrides','card_operation_prohibited')],
        'draw_pile_count':len(world.zones[('DRAW_PILE',None,None)]),
        'discard_pile':[card_view(world,c) for c in world.zones[('DISCARD_PILE',None,None)]],
        'response_windows':active_windows,'dying':[r['dying'] for r in world.resolution_stack],
        'usage_counters':[{'key':list(k),'value':v} for k,v in world.usage_counter.items() if not any(x in world.cards for x in k if isinstance(x,str))],
        'skill_turn_marks':public_turn_marks(world),
        'rule_modifiers':[{'rule':m.property,'value':m.value,'operation':m.operation,'affected_player':m.player,
                          'source_skill':m.source_skill,'expires':m.expires,'priority':m.priority}
                         for m in world.modifiers if m.card is None and isinstance(m.value,(int,float,bool,type(None)))],
        'public_history':history,'current_event':history[-1] if history else None,
        'visibility':{'teammate_hand':world.PROFILE.get('teammate_hand_visibility',True),
            'enemy_hand':'COUNT_ONLY_UNLESS_EXPLICITLY_REVEALED','special_zone':'NOT_EXPOSED_WITHOUT_VISIBILITY_RULE'}}


def subsets(cards,minimum=1,maximum=None):
    maximum=len(cards) if maximum is None or maximum=='AVAILABLE' else maximum
    for n in range(minimum,min(maximum,len(cards))+1):
        for selected in itertools.combinations(cards,n): yield list(selected)


def target_sets(world,player,name,materials=()):
    from .card_models import rule_for
    try:category=rule_for(name)['category']
    except KeyError:return
    if category in ('武器','防具','坐骑（-1）','坐骑（+1）','宝物'):
        yield [];return
    alive=[p for p in world.seat_order if world.players[p].alive]
    if name in ('万箭齐发','南蛮入侵','桃园结义','五谷丰登'): yield []; return
    if name in ('无中生有','闪电','桃','酒'): yield [player]; return
    if name=='铁索连环': yield []
    maximum=2 if name in ('铁索连环','借刀杀人') else 1
    if name in ('杀','火杀','雷杀'): maximum=world.slash_target_limit(player,materials)
    minimum=2 if name=='借刀杀人' else 1
    for n in range(minimum,maximum+1):
        for targets in itertools.permutations(alive,n): yield list(targets)


def action(world,player,kind,operation,args):
    value={'actor':player,'type':kind,'operation':operation,'parameters':args,'revision':len(world.commands)}
    value['action_id']=hashlib.sha256(encoded(value).encode('utf8')).hexdigest()[:24]
    return value


PROBE_FAILURES = []


def probe(world,operation,args,choices=None):
    trial=fork(world)
    try: execute(trial,operation,resolve_refs(world,args),choices); return True
    except SkillChoiceRequired: return True  # Executable entry that explicitly suspends for a decision.
    except (RuleError, UnsupportedRule) as error:
        if len(PROBE_FAILURES) < 30:
            PROBE_FAILURES.append(f"{type(error).__name__}: {error}")
        return False


def execute(world,operation,args,choices=None):
    if operation=='_agent_dying_pass':
        world._agent_rescue_passes.append(args['player'])
        # 多个濒死可能嵌套（例如技能自损体力又造成他人濒死）。当所有活着的
        # 玩家都已放弃救援时，循环结算每一个仍挂起的濒死，避免留下无法操作
        # 的悬挂濒死状态。
        for _ in range(len(world.players) + 8):
            if not world.resolution_stack:
                break
            if not all(not p.alive or pid in world._agent_rescue_passes
                       for pid, p in world.players.items()):
                break
            target = world.resolution_stack[-1]['dying']
            if (target not in world.players
                    or (world.players[target].alive
                        and world.players[target].hp > 0)):
                break
            world._skill_choices = copy.deepcopy(choices or {})
            world.resolve_dying(target, rescue_exhausted=True)
    else: return world.command(operation,skill_choices=copy.deepcopy(choices or {}),**args)


def controller(world):
    actor=world.turn_state['actor']
    if actor and world.players[actor].alive: return actor
    if actor: return world.next_player(actor)
    return next(p for p in world.seat_order if world.players[p].alive)


def conversion_candidates(world,player,targets=None,window=None,rescue=None):
    for (pid,sid),data in world.standard_runtime.installed.items():
        rule=data['program'].get('conversion')
        if pid!=player or not rule or not world.standard_runtime.enabled(world,pid,sid): continue
        cards=world.cards_in_zones(player,rule['zones'])
        for selected in subsets(cards,rule['count'],rule['count']):
            if rule.get('suit_match') and len({world.effective(uid,'suit',player) for uid in selected})!=1:
                continue
            if rule.get('history'):
                from .history_conversion_mechanisms import eligible_names
                for output in eligible_names(world,player,rule,selected):
                    if world.usage_counter.get((player,sid,'turn',world.turn_state['number']),0)>=rule['turn_limit']:continue
                    if window and next(r for r in world.response_windows if r.window_id==window).operation!='use_card':continue
                    groups=[None] if window or rescue else target_sets(world,player,output,selected)
                    for group in groups:
                        yield 'USE_SKILL_CARD','use_skill_card',{'player':player,'skill':sid,'cards':selected,'name':output,
                            'targets':group,'window_id':window,'rescue_target':rescue}
                continue
            awakened=bool(rule.get('awakened_when') and world.standard_runtime.eval(
                rule['awakened_when'],
                {'world':world,'owner':player,'skill_id':sid,'args':{},'event':None}))
            if awakened and rule.get('tier_outputs'):
                # 觉醒后的转化可输出本回合尚未以此法使用过的基本牌。
                available=world.standard_runtime.eval(rule['tier_outputs'],
                    {'world':world,'owner':player,'skill_id':sid,'args':{},'event':None}) or []
                for output in available:
                    groups=[None] if window or rescue else target_sets(world,player,output,selected)
                    for group in groups:
                        yield 'USE_SKILL_CARD','use_skill_card',{'player':player,'skill':sid,
                            'cards':selected,'name':output,'targets':group,'window_id':window,
                            'rescue_target':rescue}
                continue
            name=rule.get('name_map',{}).get(world.effective(selected[0],'name',player)) if rule.get('name_map') else rule['outputs'][0]
            groups=[None] if window or rescue else target_sets(world,player,name,selected)
            for group in groups:
                yield 'USE_SKILL_CARD','use_skill_card',{'player':player,'skill':sid,'cards':selected,
                    'targets':group,'window_id':window,'rescue_target':rescue}


def candidates(world,player,active_options=None):
    if world.match_state['ended']: return
    if not world.players[player].alive:
        # 阵亡玩家的响应窗口在死亡时可能尚未关闭；只允许其“放弃响应”，
        # 以便结算继续，不授予任何出牌/用牌能力。
        for r in world.response_windows:
            if r.result is None and r.responder == player and r.allow_pass:
                yield 'PASS','respond',{'window_id':r.window_id,'uid':None}
        return
    if world.resolution_stack:
        target=world.resolution_stack[-1]['dying']
        if player not in world._agent_rescue_passes:
            for uid in world.cards_in(player,'手牌'):
                if world.effective(uid,'name',player) in (('桃','酒') if player==target else ('桃',)):
                    yield 'RESCUE','rescue',{'actor':player,'target':target,'uid':uid}
            yield from conversion_candidates(world,player,rescue=target)
            from .ji_runtime_extensions import rescue_options
            for sid,args in rescue_options(world,player,target):
                yield 'RESCUE','rescue_skill',{'player':player,'skill':sid,**args}
            yield 'PASS','_agent_dying_pass',{'player':player,'target':target}
        return
    if world.pending_chains:
        if player==controller(world): yield 'CONTINUE','resume_chain',{}
        return
    # Nested children complete before their enclosing card/skill continuation.
    for eid,p in reversed(list(world.pending_draws.items())):
        if world.continuation_ready(p):
            if player==controller(world):yield 'CONTINUE','resume_draw',{'event_id':eid}
            return
    for eid,p in reversed(list(world.pending_skills.items())):
        if world.continuation_ready(p):
            if player==(p['owner'] if world.players[p['owner']].alive else controller(world)):
                yield 'CONTINUE','resume_skill',{'event_id':eid}
            return
    if world.pending_uses:
        for use_id,p in world.pending_uses.items():
            if (p.get('declaration') or p.get('continuation')) and world.continuation_ready(p):
                if player==controller(world):yield 'CONTINUE','resume_use',{'use_id':use_id}
                return
            if p.get('awaiting_card_selection') and p.get('selection_player',p['source'])==player:
                cards=p['pool'] if p['name']=='五谷丰登' else world.effect_selection_cards(p['name'],p['target'])
                for uid in cards:
                    yield 'SELECT_CARD','choose_trick_card',{'player':player,'use_id':use_id,'uid':card_ref(world,player,uid)}
            if p.get('stage')=='FIRE_REVEAL' and p['target']==player:
                for uid in world.cards_in(player,'手牌'): yield 'REVEAL_CARD','choose_fire_attack',{'player':player,'use_id':use_id,'uid':uid}
            if p.get('stage')=='FIRE_COST' and p['source']==player:
                for uid in world.cards_in(player,'手牌'):
                    if world.effective(uid,'suit',player)==p.get('revealed_suit'):
                        yield 'PAY_COST','choose_fire_attack',{'player':player,'use_id':use_id,'uid':uid}
                yield 'PASS','choose_fire_attack',{'player':player,'use_id':use_id,'uid':None}
            if p.get('waiting_dying') and player==controller(world): yield 'CONTINUE','resume_use',{'use_id':use_id}
        for r in world.response_windows:
            if r.result is not None or r.responder!=player or any(p.get('response_flow',{}).get('window')==r.window_id for p in world.pending_uses.values()): continue
            for uid in world.cards_in(player,'手牌'):
                if world.response_matches(world.effective(uid,'name',player,'response'),r.requested_response):
                    yield 'RESPOND','respond',{'window_id':r.window_id,'uid':uid}
            if r.allow_pass: yield 'PASS','respond',{'window_id':r.window_id,'uid':None}
            yield from conversion_candidates(world,player,window=r.window_id)
            yield 'USE_EQUIPMENT','respond_equipment',{'player':player,'window_id':r.window_id}
            if world.weapon_name(player)=='丈八蛇矛':
                for cards in subsets(world.cards_in(player,'手牌'),2,2):
                    yield 'USE_WEAPON_CARD','use_weapon_card',{'player':player,'cards':cards,'window_id':r.window_id}
        return
    if world.pending_skills or world.pending_draws:
        return
    if not world.match_state['started']:
        if player==world.seat_order[0]: yield 'START_MATCH','start_match',{}
        return
    actor=world.turn_state['actor']
    if not actor:
        queued=next((q for q in world.extra_turn_queue if world.players[q['player']].alive),None)
        if queued:
            if player==queued['player']:yield 'START_TURN','start_turn',{'player':player,'extra':True}
            return
        previous=world._normal_turn_anchor or next((e.source for e in reversed(world.events) if e.event_type=='TURN_START'),None)
        next_player=world.next_player(previous) if previous else next(p for p in world.seat_order if world.players[p].alive)
        if player==next_player: yield 'START_TURN','start_turn',{'player':player}
        return
    if player!=controller(world): return
    phase=world.phase_state['phase']
    if phase is None:
        if not world.players[actor].alive:
            yield 'END_TURN','end_turn',{}
            return
        nxt=world.next_phase()
        if nxt is not None: yield 'ADVANCE_PHASE','start_phase',{'phase':nxt}
        else: yield 'END_TURN','end_turn',{}
        return
    if phase=='PLAY' and world.players[actor].alive:
        for uid in world.cards_in(player,'手牌'):
            name=world.effective(uid,'name',player)
            groups=[[]] if world.cards[uid].category in ('武器','防具','坐骑（-1）','坐骑（+1）') else target_sets(world,player,name,[uid])
            for targets in groups:
                yield 'USE_CARD','use_card',{'player':player,'uid':uid,'targets':targets}
                if name=='杀' and world.weapon_name(player)=='朱雀羽扇':
                    yield 'USE_CARD','use_card',{'player':player,'uid':uid,'targets':targets,'weapon_options':{'fan':True}}
        yield from conversion_candidates(world,player)
        if world.weapon_name(player)=='丈八蛇矛':
            for cards in subsets(world.cards_in(player,'手牌'),2,2):
                for targets in target_sets(world,player,'杀',cards): yield 'USE_WEAPON_CARD','use_weapon_card',{'player':player,'cards':cards,'targets':targets}
        for event in world.events:
            if event.payload.get('followup_available') and event.payload.get('followup_source')==player:
                for uid in world.cards_in(player,'手牌'):
                    yield 'FOLLOWUP_SLASH','use_followup_slash',{'player':player,'previous_use':event.event_id,'uid':uid}
        for (pid,sid),data in world.standard_runtime.installed.items():
            program=data['program']
            if pid!=player or not program.get('active') or not world.standard_runtime.enabled(world,pid,sid): continue
            if active_options is not None and sid in active_options:
                for option in active_options[sid]:
                    yield 'ACTIVATE_SKILL','activate_skill',{'player':player,'skill':sid,**option}
                continue
            from .active_mechanisms import active_options as mechanism_options
            from .resource_rhythm_mechanisms import options as state_options
            options=state_options(world,player,sid,program)
            if options is None:
                from .offer_discard_mechanisms import options as discard_options
                options=discard_options(world,player,sid,program)
            if options is None:
                from .history_conversion_mechanisms import rank_options
                options=rank_options(world,player,sid,program)
            if options is None:options=mechanism_options(world,player,program)
            if options is None:
                from .ji_runtime_extensions import active_options as extension_options
                options=extension_options(world,player,sid,program)
            if options is not None:
                if program.get('condition') and not world.standard_runtime.eval(program['condition'],
                    {'world':world,'owner':player,'skill_id':sid,'args':{}}):continue
                for option in options:yield 'ACTIVATE_SKILL','activate_skill',{'player':player,'skill':sid,**option}
                continue
            rule=program.get('cards')
            selections=subsets(world.cards_in_zones(player,rule['zones']),rule['min'],rule['max']) if rule else [[]]
            if rule and rule.get('same_color'):
                selections=[cards for cards in selections
                            if len({world.effective(uid,'color',player) for uid in cards})<=1]
            if rule and rule.get('names'):
                selections=[cards for cards in selections
                            if all(world.effective(uid,'name',player) in rule['names'] for uid in cards)]
            for cards in selections:
                targets=([list(group) for n in range(program['target']['min'],program['target']['max']+1) for group in itertools.permutations(world.players,n)] if 'min' in program.get('target',{}) else
                         [list(pair) for pair in itertools.combinations(world.players,program['target']['count'])]
                         if program.get('target',{}).get('count') else list(world.players) if 'target' in program else [None])
                if program.get('target',{}).get('without_mark'):
                    mark=program['target']['without_mark']
                    targets=[t for t in targets if not isinstance(t,str)
                             or not world.players[t].character.marks.get(mark,0)]
                if program.get('target',{}).get('exclude_phase_recipients'):
                    # 本阶段已经获得过本技能牌的角色不能再被指定（界仁德）。
                    targets=[t for t in targets if not isinstance(t,str) or not world.usage_counter.get(
                        (player,sid,'recipient',world.phase_state['number'],t),0)]
                for target in targets:
                    # 收牌控制必须针对“实际能收到牌”的目标；否则会生成一个
                    # 无状态变化的合法动作，规划器会反复选择它形成空转。
                    if program.get('reveal_control'):
                        from .advanced_mechanisms import reveal_control_options
                        single=target if isinstance(target,str) else (
                            target[0] if isinstance(target,list) and len(target)==1 else None)
                        if not reveal_control_options(world,player,sid,program,single):continue
                    yield 'ACTIVATE_SKILL','activate_skill',{'player':player,'skill':sid,'cards':cards,'target':target}
        yield 'END_PLAY_PHASE','end_phase',{}
    elif phase=='DISCARD' and world.players[actor].alive:
        excess=max(0,world.hand_limit_count(player)-world.hand_limit(player))
        if excess:
            for cards in subsets(world.cards_in(player,'手牌'),excess,excess):
                yield 'DISCARD','move_cards',{'uids':cards,'zone':'DISCARD_PILE','reason':'discard','actor':player}
        else: yield 'ADVANCE_PHASE','end_phase',{}
    else: yield 'ADVANCE_PHASE','end_phase',{}


def choice_answers(error):
    world=error.decision_world; player=error.owner; event=error.event
    request=error.request; kind=request['type']; runtime=world.standard_runtime
    refs={}
    def ref(uid):
        value=card_ref(world,player,uid); refs[encoded(value)]=uid; return value
    def output(value): return {'answer':value,'mapping':dict(refs)}
    from .ji_runtime_extensions import choice_values
    values=choice_values(error,ref)
    if values is not None:
        for value in values:yield output(value)
        return
    if kind=='virtual_basic_card':
        yield output(False)
        for name in request['allowed_names']:
            for targets in target_sets(world,player,name): yield output({'name':name,'targets':targets})
    elif kind=='choose_suit':
        for suit in ('spade','heart','club','diamond'): yield output(suit)
    elif kind=='reveal_with_drawn':
        for cards in itertools.combinations(request['candidates'],request['count']):
            if set(request['required'])<=set(cards): yield output({'cards':[ref(c) for c in cards]})
    elif kind=='commit_reveal_card':
        for uid in request['candidates']:yield output(ref(uid))
    elif kind=='revealed_hand_control':
        for option in request['options']:yield output(option)
    elif kind=='select_skill_card':
        for uid in request['candidates']:yield output(ref(uid))
    elif kind=='select_cards':
        # 选择 min..max 张牌；min 小于 max 时同时给出较少张数的组合（如“至多两张”）。
        count=request.get('max')
        if not isinstance(count,int) or count<0: raise UnsupportedRule('select_cards requires fixed count')
        minimum=request.get('min',count)
        for size in range(minimum,count+1):
            for cards in itertools.combinations(request['candidates'],size):
                yield output({'cards':[ref(c) for c in cards]})
    elif kind=='give_revealed_or_slash':
        for option in request['options']:yield output(option)
    elif kind=='equipment_or_disable':
        for option in request['options']:yield output(option)
    elif kind=='transfer_hand_card':
        for uid in request['candidates']:yield output(ref(uid))
    elif kind=='optional_resource_damage':
        yield output(False);yield output(True)
    elif kind=='choose_revealed_card':
        # These exact cards have been publicly revealed. Do not turn them back
        # into hidden-hand indices for the receiving player's choice.
        for uid in request['candidates']: yield output(uid)
    elif kind=='allocate_viewed_cards':
        for recipients in itertools.product(request['recipients'],repeat=len(request['cards'])): yield output(list(recipients))
    elif kind=='continue_judgment':
        yield output(False); yield output(True)
    elif kind=='discard_two_or_take_damage':
        yield output('damage')
        for cards in subsets(world.cards_in(player,'手牌'),2,2): yield output({'operation':'discard','cards':[ref(c) for c in cards]})
    elif kind=='tuxi_plan':
        # 突袭：少摸 k 张并从 k 名其他角色各获得一张手牌。
        for option in request.get('options',[]): yield output(option)
    elif kind=='jiangchi_mode':
        # 将驰：两项择一。
        for option in request.get('options',[]): yield output(option)
    elif kind in ('juzhan_gain_card','yaoming_card'):
        # 从给定牌中选择一张。
        for uid in request.get('options',[]): yield output(uid)
    elif kind in ('choose_mode', 'xuanhuo_choice', 'miji_count', 'taoxin_choice'):
        # 通用“择一”模式窗口（如节钺的目标二选一、眩惑的响应枚举、秘计的张数选择）。
        for option in request.get('options',[]): yield output(option)
    elif kind=='select_huashen_cards':
        # 化身：从若干未亮出的武将牌中选 min..max 张弃置（化身牌不是实体牌，不做牌引用）。
        count=request.get('max')
        if not isinstance(count,int) or count<1: raise UnsupportedRule('select_huashen_cards requires fixed count')
        minimum=request.get('min',count)
        for size in range(minimum,count+1):
            for items in itertools.combinations(request['candidates'],size): yield output(list(items))
    elif kind=='yaoming_mode':
        # 邀名：两种方式择一。
        for option in request.get('options',[]): yield output(option)
    elif kind in ('yaoming_target','select_player','xuanhuo_slash_target'):
        # 邀名：选择满足条件的角色。
        for candidate in request.get('candidates',[]): yield output(candidate)
    elif error.skill.startswith('card.'):
        yield output(False)
        if kind=='activate_or_pass': yield output(True)
        elif kind=='discard_or_source_draw':
            for uid in request['candidates']: yield output({'card':ref(uid)})
        elif kind=='discard_one_mount':
            for uid in request['candidates']: yield output({'card':ref(uid)})
        elif kind in ('discard_two_for_hit','prevent_damage_and_discard'):
            for cards in subsets(request['candidates'],min(2,len(request['candidates'])),min(2,len(request['candidates']))):
                yield output({'cards':[ref(c) for c in cards]})
        else: raise UnsupportedRule('Equipment decision schema not enumerated')
    elif kind=='activate_or_pass':
        matches=[(pid,data) for (pid,sid),data in runtime.installed.items() if sid==error.skill
                 and pid==request.get('skill_owner',error.owner)]
        hook_owner=None; hook=None
        for owner,data in matches:
            program=data['program']
            for candidate in ([program] if 'stage' in program else [])+program.get('listeners',[]):
                ctx={'world':world,'owner':owner,'skill_id':error.skill,'event':event,'args':{}}
                if candidate.get('stage')==event.stage and (candidate.get('persistent_rule') or runtime.enabled(world,owner,error.skill)) and runtime.eval(candidate['when'],ctx): hook_owner=owner; hook=candidate; break
            if hook: break
        if not hook:
            # 触发在派发时成立，但在枚举时无法重建 when（例如逐鹿内部换牌）。
            # 只提供“放弃”，对局继续；非法回答仍会被真实 handler 拒绝。
            yield output(False)
            return
        yield output(False)
        rule=hook.get('choice_cards')
        ctx={'world':world,'owner':hook_owner,'event':event,'args':{}}
        owner=runtime.eval(rule.get('owner',{'ref':'owner'}),ctx) if rule else hook_owner
        selections=subsets(world.cards_in_zones(owner,rule['zones']),rule['min'],rule['max']) if rule else [[]]
        needs_target=bool(hook.get('choice_target')) or any(e['op'] in ('TRANSFER_DAMAGE_TO_CHOSEN_OTHER','REDIRECT_TO_CHOSEN_IN_OWNER_RANGE','JIE_TIANXIANG') for e in hook['effects'])
        for cards in selections:
            for target in (list(world.players) if needs_target else [None]):
                answer={'activate':True}
                if rule: answer['cards']=[ref(c) for c in cards]
                if target is not None: answer['target']=target
                yield output(answer)
    else: raise UnsupportedRule('Decision schema not enumerated: '+kind)


class SkillChoiceAborted(Exception):
    """技能询问在当前位置没有任何可执行答案：安全跳过该技能效果。"""

    def __init__(self, error, reason):
        self.owner = getattr(error, 'owner', None)
        self.skill = getattr(error, 'skill', None)
        self.stage = getattr(getattr(error, 'event', None), 'stage', None)
        self.request = getattr(error, 'request', None) or {}
        self.choice_kind = self.request.get('type')
        self.reason = reason
        super().__init__(reason)


def diagnostics(world):
    if not hasattr(world, 'diagnostics'):
        world.diagnostics = []
    return world.diagnostics


def skipped_signatures(world):
    if not hasattr(world, '_skipped_signatures'):
        world._skipped_signatures = set()
    return world._skipped_signatures


def _skip_signature(world, operation, args):
    return (len(world.commands), operation, encoded(args))


def _record_skip(world, operation, args, error, reason):
    skipped_signatures(world).add(_skip_signature(world, operation, args))
    record = {'kind': 'SKILL_ABORT', 'operation': operation,
              'skill': getattr(error, 'skill', None),
              'owner': getattr(error, 'owner', None),
              'choice_kind': (getattr(error, 'request', None) or {}).get('type'),
              'stage': getattr(getattr(error, 'event', None), 'stage', None),
              'reason': reason, 'revision': len(world.commands),
              'args': encoded(args)[:500]}
    diagnostics(world).append(record)
    return record


def _record_defect(world, operation, args, error):
    record = {'kind': 'ENGINE_DEFECT', 'operation': operation,
              'error': type(error).__name__, 'message': str(error)[:500],
              'traceback': traceback.format_exc()[-4000:],
              'revision': len(world.commands)}
    skipped_signatures(world).add(_skip_signature(world, operation, args))
    diagnostics(world).append(record)
    return record


def pending_options(world,operation,args,choices,error):
    options=[]; key=error.owner+':'+error.skill
    PROBE_FAILURES.clear()
    for item in choice_answers(error):
        answered=copy.deepcopy(choices)
        answered.setdefault(key,[]).append(resolve_refs(error.decision_world,item['answer'],item['mapping']))
        if probe(world,operation,args,answered): options.append(item)
    if not options:
        raise SkillChoiceAborted(
            error, 'no executable answer: ' + ' | '.join(PROBE_FAILURES[:8]))
    frames={p:observe(error.decision_world,p,ignore_pending=True) for p in world.players}
    if error.request.get('public_context') is not None:frames[error.owner]['choice_context']=copy.deepcopy(error.request['public_context'])
    for player in frames: frames[player]['current_event']=public_event(error.decision_world,error.event,player)
    if error.request['type'] in ('allocate_viewed_cards','support_reorder','guanxing_plan'):
        frames[error.owner]['private_view']=[card_view(error.decision_world,c) for c in error.request['cards']]
    return {'operation':operation,'arguments':args,'choices':choices,'owner':error.owner,'skill':error.skill,
        'skill_owner':error.request.get('skill_owner',error.owner),
        'event_id':error.event_id,'stage':error.event.stage,'kind':error.request['type'],'options':options,'frames':frames}


def legal_actions(world,player):
    if player not in world.players: raise RuleError('Unknown action owner')
    if world.match_state['ended']: return []
    if world._agent_pending:
        pending=world._agent_pending
        if player!=pending['owner']: return []
        return [action(world,player,'PASS' if o['answer'] is False else 'CHOOSE','_answer_choice',{'answer':o['answer']}) for o in pending['options']]
    result=[]; seen=set()
    proposed=list(candidates(world,player))
    # Prepare closed history and immutable rule data once, rather than copying
    # the whole match independently for every candidate legality probe.
    if len(proposed)>1 and not getattr(world,'_disposable_search_branch',False):
        from .simulation_copy import simulation_world
        probe_world=simulation_world(world)
    else:probe_world=world
    skipped=skipped_signatures(world)
    for kind,operation,args in proposed:
        signature=encoded((operation,args))
        if _skip_signature(world,operation,args) in skipped: continue
        if signature in seen: continue
        seen.add(signature)
        # Private administrative helpers are checked by the same world rules in a fork.
        if operation=='_agent_dying_pass' or probe(probe_world,operation,args): result.append(action(world,player,kind,operation,args))
    return result


def step(world,selected):
    if not isinstance(selected,dict) or selected.get('actor') not in world.players: raise RuleError('Action requires known actor')
    legal=legal_actions(world,selected['actor'])
    if not any(selected==a for a in legal): raise RuleError('Action is stale, forged or not legal for this player')
    return world.command('agent_action',action=copy.deepcopy(selected))


def apply_action(world,selected):
    choices={}
    if world._agent_pending:
        pending=world._agent_pending
        item=next(o for o in pending['options'] if o['answer']==selected['parameters']['answer'])
        operation=pending['operation']; args=pending['arguments']; choices=copy.deepcopy(pending['choices'])
        choices.setdefault(pending['owner']+':'+pending['skill'],[]).append(resolve_refs(world,item['answer'],item['mapping']))
    else: operation=selected['operation']; args=resolve_refs(world,selected['parameters'])
    trial=fork(world)
    try:
        execute(trial,operation,args,choices)
    except SkillChoiceRequired as error:
        try:
            world._agent_pending=pending_options(world,operation,args,choices,error)
        except SkillChoiceAborted as abort:
            record=_record_skip(world,operation,args,abort,abort.reason)
            world._agent_pending=None; world._agent_interactive=False
            return {'status':'SKIPPED','reason':abort.reason,'diagnostic':record}
        return {'status':'AWAITING_CHOICE','owner':error.owner,'event_id':error.event_id}
    except Exception as error:  # noqa: BLE001 - 安全兜底：任何集成缺陷不得中断对局
        record=_record_defect(world,operation,args,error)
        world._agent_pending=None; world._agent_interactive=False
        return {'status':'SKIPPED','reason':f'{type(error).__name__}: {error}',
                'diagnostic':record}
    old_commands=world.commands
    world.__dict__.update(trial.__dict__)
    world.commands=old_commands
    world._agent_interactive=False
    world._agent_pending=None
    if operation=='rescue' or operation=='resolve_dying' or not world.resolution_stack: world._agent_rescue_passes=[]
    return {'status':'APPLIED','ended':world.match_state['ended'],'winner':world.match_state['winner']}
