"""Resource search v2: public posterior, elimination priority and phase cleanup."""
import copy
import time
import json
from dataclasses import asdict
from functools import lru_cache
from collections import defaultdict
from collections import Counter
from .hand_belief import HandBelief
from .simulation_copy import simulation_world,branch,readonly
from world_model.card_models import rule_for
from world_model.agent_api import observe
from world_model.agent_api import candidates as action_candidates,action as make_action,probe,encoded

@lru_cache(maxsize=64)
def decision_rule(name):
    return readonly(rule_for(name))


class AggressiveResourceSearch:
    def check_deadline(self):
        deadline=getattr(self,'_deadline',None)
        if deadline is not None and time.perf_counter()>=deadline:
            raise TimeoutError('decision_search_budget')

    def __init__(self,samples=3,extra_actions=6,max_nodes=1024,representatives=2,beam=4,
                 max_depth=128,max_resolution_actions=256):
        self.samples=samples;self.extra_actions=extra_actions;self.max_nodes=max_nodes
        self.representatives=representatives;self.beam=beam
        self.max_depth=max_depth;self.max_resolution_actions=max_resolution_actions
        if min(samples,max_nodes,representatives,beam,max_depth,max_resolution_actions)<1 or extra_actions<0:
            raise ValueError('Search budgets must be positive; extra_actions must be nonnegative')
        self.nodes=0;self.cut=False;self.rollout_cuts=0
        self.cut_reasons=Counter()

    def settings(self):
        return {'samples':self.samples,'extra_actions':self.extra_actions,
                'max_nodes_per_sample':self.max_nodes,'representatives_per_family':self.representatives,
                'beam':self.beam,'max_depth':self.max_depth,
                'max_resolution_actions':self.max_resolution_actions}

    def side(self,w,pid,team):
        return 1 if pid in w.players and w.players[pid].team==team else -1

    def material_matches(self,w,uid,owner,rule):
        view=w.card_view(uid,owner)
        return (not rule.get('color') or view['color']==rule['color']) and (
            not rule.get('suit') or view['suit']==rule['suit']) and (
            not rule.get('name_map') or view['name'] in rule['name_map'])

    def potential(self,w,pid):
        """Future play potential from card contracts and conversion IR, not legality."""
        if not w.players[pid].alive:return 0.0
        hand=w.cards_in(pid,'手牌');slash=set();other=0
        for uid in hand:
            name=w.effective(uid,'name',pid);r=decision_rule(name)
            if name in ('杀','火杀','雷杀'):slash.add(uid)
            elif any(t['event']=='PHASE_ACTIVE_WINDOW' for t in r['activation']):
                if any(e['op'] in ('DAMAGE','REVEAL_HAND_CARD','CARD_MOVE') for e in r['effects']):other+=1
        converted=0
        for (owner,sid),data in w.standard_runtime.installed.items():
            if owner!=pid or not w.standard_runtime.enabled(w,pid,sid):continue
            rule=data['program'].get('conversion')
            if rule and any(n in ('杀','火杀','雷杀') for n in rule['outputs']):
                materials=[u for u in w.cards_in_zones(pid,rule['zones']) if self.material_matches(w,u,pid,rule)]
                if rule['count']==1:slash.update(materials)
                else:converted=max(converted,len(materials)//rule['count'])
        quota=w._numeric_rule('slash_limit',1,pid)
        attacks=max(len(slash),converted)
        if quota is not None:attacks=min(attacks,max(0,quota))
        return min(8.0,attacks+other)

    def skip_probability(self,w,pid,phase):
        if not w.players[pid].face_up:return 1.0
        if pid==w.turn_state['actor'] and w._last_phase<w.PHASES.index(phase) and phase in w.turn_state.get('skip_phases',[]):return 1.0
        probability=0.0
        pile=w.zones[('DRAW_PILE',None,None)]
        for uid in w.cards_in(pid,'判定区的牌'):
            rule=decision_rule(w.effective(uid,'name',pid));delayed=rule.get('delayed',{})
            if delayed.get('success',{}).get('op')!='SKIP_PHASE' or delayed['success']['phase']!=phase:continue
            condition=delayed['condition'];wrong=condition.get('suit_not')
            p=sum(w.effective(c,'suit',pid,'judgment')!=wrong for c in pile)/len(pile) if pile else .75
            probability=1-(1-probability)*(1-p)
        return probability

    def components(self,w,team):
        terminal=0
        if w.match_state['ended']:terminal=1000000 if w.match_state['winner']==team else -1000000
        resources=0;elimination=0;attack=0;opportunity=0;quality=0
        for pid,p in w.players.items():
            side=self.side(w,pid,team)
            cards=sum(len(v) for (z,owner,_),v in w.zones.items() if owner==pid and z in ('HAND','EQUIPMENT','SPECIAL_ZONE'))
            resources+=side*(2*max(0,p.hp)+cards)
            if not p.alive:
                elimination+=-120 if side==1 else 100
                continue
            # HP and cards are already counted once in resources. No additional
            # injury or retained-card reward may double-count that same change.
            power=self.potential(w,pid)
            available=1-self.skip_probability(w,pid,'PLAY')
            expected_draw=2*(1-self.skip_probability(w,pid,'DRAW'))
            overflow=max(0,len(w.cards_in(pid,'手牌'))+expected_draw-w.hand_limit(pid))
            # Ordinary cards already have resource value. Only charge denied
            # opportunities; rewarding retained output twice makes passing win.
            opportunity-=side*((1.2*power+min(overflow,power))*(1-available))
        return {'terminal':terminal,'elimination':elimination,'resources':resources,
                'attack_pressure':round(attack,4),'play_opportunity':round(opportunity,4),
                'card_quality':round(quality,4)}

    def card_quality(self,w,uid,pid):
        """Small utility tie-breaks; card count is scored separately."""
        r=decision_rule(w.effective(uid,'name',pid));ops={e['op'] for e in r['effects']}
        if 'SATISFY_RESPONSE' in ops or 'NEGATE_PREVIOUS_EFFECT' in ops:return .25
        if 'RECOVER' in ops:return .20
        if 'EQUIP' in ops:return .35 if w.locate(uid)[0]=='EQUIPMENT' else .10
        return 0.0

    def value(self,w,team):return sum(self.components(w,team).values())

    def effects(self,w,a):
        p=a['parameters'];kind=a['type'];pid=a['actor']
        if kind in ('USE_CARD','FOLLOWUP_SLASH','RESPOND','RESCUE') and isinstance(p.get('uid'),str) and p.get('uid') in w.cards:
            return decision_rule(w.effective(p['uid'],'name',pid))['effects']
        if kind=='USE_SKILL_CARD':
            rule=w.standard_runtime.installed[(pid,p['skill'])]['program']['conversion']
            name=rule.get('name_map',{}).get(w.effective(p['cards'][0],'name',pid)) if rule.get('name_map') else rule['outputs'][0]
            return decision_rule(name)['effects'] if name is not None else []
        if kind=='USE_WEAPON_CARD':return decision_rule('杀')['effects']
        if kind=='ACTIVATE_SKILL':return w.standard_runtime.installed[(pid,p['skill'])]['program']['effects']
        if kind=='CHOOSE' and w._agent_pending:
            answer=p.get('answer')
            if isinstance(answer,dict) and answer.get('name'):return decision_rule(answer['name'])['effects']
            pending=w._agent_pending
            data=w.standard_runtime.installed.get((pending.get('skill_owner',pending['owner']),pending['skill']),{})
            program=data.get('program',{})
            if isinstance(answer,dict) and answer.get('activate'):
                hook=next((h for h in program.get('listeners',[]) if h['stage']==pending['stage']),program)
                return hook.get('effects',[])
        return []

    def hint(self,w,a,team):
        """Cheap ranking only. Executed world outcomes determine final scores."""
        p=a['parameters'];pid=a['actor'];side=self.side(w,pid,team)
        if a['type']=='END_PLAY_PHASE':return -side*max(0,len(w.cards_in(pid,'手牌'))-w.hand_limit(pid))
        if a['type']=='DISCARD':return -side*sum(1+self.card_quality(w,u,pid) for u in p.get('uids',[]))
        if a['type']=='PASS':return 0.0
        if a['type']=='RESPOND':return side*1.5
        if a['type']=='CHOOSE' and isinstance(p.get('answer'),list):
            # Allocation choices expose recipients through the world action contract.
            return sum(self.side(w,x,team) for x in p['answer'] if isinstance(x,str) and x in w.players)
        answer=p.get('answer') if isinstance(p.get('answer'),dict) else {}
        targets=p.get('targets') or [p.get('target') or p.get('rescue_target') or answer.get('target') or pid]
        rescue_context=a['type']=='RESCUE' or p.get('rescue_target') is not None
        self_dying_rescue=(rescue_context and targets==[pid] and w.players[pid].hp<=0
                           and any(frame.get('dying')==pid for frame in w.resolution_stack))
        costs=len(p.get('cards',[])) or (1 if isinstance(p.get('uid'),str) and p.get('uid') in w.cards else 0)
        score=-side*(costs+sum(self.card_quality(w,u,pid) for u in p.get('cards',[])))
        def walk(effects,probability=1.0):
            nonlocal score
            for e in effects:
                # These are mutually exclusive card-contract branches. Ordinary
                # active wine never receives its dying-only recovery estimate.
                if e.get('if')=='ACTIVE_USE' and rescue_context:continue
                if e.get('if')=='SELF_DYING_RESCUE' and not self_dying_rescue:continue
                op=e['op'];amount=e.get('amount',1)
                amount=amount if isinstance(amount,(int,float)) else 1
                if op=='DAMAGE':
                    for target in targets:
                        if target not in w.players:continue
                        target_side=self.side(w,target,team)
                        value=2*amount
                        if amount>=w.players[target].hp:value+=80 if target_side==-1 else 120
                        score-=target_side*value*probability
                elif op=='RECOVER':
                    for target in targets:
                        if target in w.players:score+=self.side(w,target,team)*2*min(amount,w.players[target].max_hp-w.players[target].hp)
                elif op=='DRAW':
                    count=e.get('count',1)
                    count=count if isinstance(count,int) else len(p.get('cards',[]))
                    score+=side*count
                elif op=='TRANSFER_SELECTED':
                    target=targets[0]
                    if target in w.players:
                        score+=self.side(w,target,team)*len(p.get('cards',[]))
                        from .transfer_plans import transfer_hint
                        score+=side*transfer_hint(w,pid,target,p.get('cards',[]))
                elif op=='EQUIP':score+=side*(costs+.3)
                # Wine bonus is a world state, not earned damage. Its benefit
                # appears only when a subsequent Slash actually resolves.
                elif op=='WINE_NEXT_SLASH_BONUS':pass
                elif op=='CARD_MOVE' and e.get('to')=='CARD_USER_HAND':score+=side*2
                elif op=='OPTIONAL_DISCARD':score-=side
                elif op=='DISCARD_SELECTED':score-=side*len(p.get('cards',[]))
                elif op=='JUDGE_BRANCH':
                    for b in e['branches']:walk(b['effects'],probability*.25)
                elif op=='RECAST_DRAW':score+=side
                elif op=='SKIP_PHASE':score+=side
        walk(self.effects(w,a))
        if a['type']=='ACTIVATE_SKILL':
            data=w.standard_runtime.installed[(pid,p['skill'])]['program']
            if any(e['op']=='DRAW' for e in data['effects']):
                # Equal exchanges get material diversity, not unconditional gift instructions.
                score+=side*.05*len(p.get('cards',[]))
        return score

    def family(self,w,a):
        p=a['parameters'];name=p.get('skill')
        if isinstance(p.get('uid'),str) and p.get('uid') in w.cards:name=w.effective(p['uid'],'name',a['actor'])
        if a['type']=='CHOOSE':
            answer=p.get('answer');name=answer.get('name') if isinstance(answer,dict) else None
        # Keep each target combination: a low immediate ally-attack hint must not
        # hide its eventual response/damage-trigger chain behind enemy attacks.
        targets=p.get('targets') or ([p['target']] if p.get('target') else [])
        if a['type']=='CHOOSE' and isinstance(p.get('answer'),dict):
            answer=p['answer'];targets=[answer['target']] if answer.get('target') else []
            return a['type'],name,tuple(targets),answer.get('activate')
        return a['type'],name,tuple(targets)

    def available(self,w,team=None,limit=None):
        for pid in w.seat_order:
            if team is None or limit is None or self.pending(w):actions=w.legal_actions(pid)
            else:
                raw=[];seen=set()
                for kind,operation,args in action_candidates(w,pid):
                    signature=encoded((operation,args))
                    if signature not in seen:
                        seen.add(signature);raw.append(make_action(w,pid,kind,operation,args))
                ordered=sorted(raw,key=lambda a:self.hint(w,a,team),reverse=self.side(w,pid,team)==1)
                actions=[]
                for a in ordered:
                    if len(actions)>=limit and a['type'] not in ('PASS','END_PLAY_PHASE'):continue
                    if probe(w,a['operation'],a['parameters']):actions.append(a)
            if actions:return pid,actions
        return None,[]

    def pending(self,w):
        return bool(w._agent_pending or w.resolution_stack or w.pending_uses or w.pending_chains or w.pending_skills or w.pending_draws)

    def ordered(self,w,actions,team,limit=None):
        pid=actions[0]['actor'];reverse=self.side(w,pid,team)==1
        ordered=sorted(actions,key=lambda a:self.hint(w,a,team),reverse=reverse)
        if limit is None:return ordered
        selected=ordered[:limit]
        # Skill hooks and rescue/response windows are causal links, not ordinary
        # play-card alternatives. Retain both acceptance and refusal families.
        if self.pending(w):
            represented={self.family(w,a) for a in selected}
            for a in ordered:
                family=self.family(w,a)
                if family not in represented:
                    selected.append(a);represented.add(family)
        for a in actions:
            if a['type'] in ('PASS','END_PLAY_PHASE') and a not in selected:selected.append(a)
        return selected

    def apply(self,w,a):
        trial=branch(w,a)
        if a['type']=='END_PLAY_PHASE':trial._search_discard_owner=a['actor']
        return trial

    def cleanup_pending(self,w):
        owner=getattr(w,'_search_discard_owner',None)
        if not owner:return False
        if w.turn_state['actor']!=owner or (w._last_phase>=4 and w.phase_state['phase'] is None):
            w._search_discard_owner=None;return False
        return True

    def rollout(self,w,team):
        """Budget fallback completes the current resolution, rather than scoring rollback state."""
        self.cut=True
        line=[]
        for _ in range(self.max_resolution_actions):
            self.check_deadline()
            if w.match_state['ended']:return self.leaf(w,team,line)
            if not self.pending(w) and not self.cleanup_pending(w):return self.leaf(w,team,line)
            pid,actions=self.available(w,team,1)
            if not actions:break
            if len(actions)==1:a=actions[0]
            else:a=self.ordered(w,actions,team,1)[0]
            line.append(copy.deepcopy(a))
            w=self.apply(w,a)
        self.rollout_cuts+=1
        self.cut_reasons['RESOLUTION_ACTION_LIMIT']+=1
        return self.leaf(w,team,line)

    def leaf(self,w,team,line=None):
        self._last_line=line or []
        self._last_components=self.components(w,team)
        return sum(self._last_components.values())

    def transposition_key(self,w,team,extra,depth):
        # Reuse only fully settled native-rule states. Pending events and custom
        # handlers can depend on exact history, so are never merged.
        if not getattr(self,'use_transpositions',True):return None
        if self.pending(w) or w.event_stack or getattr(w,'_search_discard_owner',None):return None
        if any(e.payload.get('followup_available') for e in w.events):return None
        if any(r.result is None for r in w.response_windows):return None
        if any(h[1] not in w._native_skill_ids for hs in w.triggers.handlers.values() for h in hs):return None
        data={'players':{p:asdict(v) for p,v in w.players.items()},
              'zones':[(k,v) for k,v in w.zones.items()],'seats':w.seat_order,
              'turn':w.turn_state,'phase':w.phase_state,'match':w.match_state,
              'usage':sorted((list(k),v) for k,v in w.usage_counter.items()),
              'modifiers':[asdict(v) for v in w.modifiers],'rng':w.rng.getstate(),
              'delayed':w.delayed_cards,'versions':w.template_versions,
              'rules':[(p,s,d['program_sha256']) for (p,s),d in w.standard_runtime.installed.items()],
              'last_phase':w._last_phase,'rescue_passes':w._agent_rescue_passes,
              'team':team,'extra':extra,'remaining_depth':self.max_depth-depth}
        return json.dumps(data,sort_keys=True,separators=(',',':'))

    def search(self,w,team,extra,depth=0,alpha=float('-inf'),beta=float('inf')):
        self.check_deadline()
        if w.match_state['ended']:return self.leaf(w,team)
        cleanup=self.cleanup_pending(w);pending=self.pending(w)
        if not pending and not cleanup and (extra<=0 or w.phase_state['phase']!='PLAY'):return self.leaf(w,team)
        if self.nodes>=self.max_nodes or depth>=self.max_depth:
            self.cut_reasons['NODE_LIMIT' if self.nodes>=self.max_nodes else 'DEPTH_LIMIT']+=1
            return self.rollout(w,team)
        key=self.transposition_key(w,team,extra,depth)
        table=getattr(self,'_transpositions',{})
        if key is not None and key in table:
            self.transposition_hits=getattr(self,'transposition_hits',0)+1
            score,line,components=table[key]
            self._last_line=copy.deepcopy(line);self._last_components=copy.deepcopy(components)
            return score
        cuts_before=sum(self.cut_reasons.values());prunes_before=getattr(self,'alpha_beta_prunes',0);pruned=False
        pid,actions=self.available(w,team,self.beam)
        if not actions:return self.leaf(w,team)
        values=[]
        maximizing=self.side(w,pid,team)==1
        for a in self.ordered(w,actions,team,self.beam):
            if self.nodes>=self.max_nodes:
                self.cut=True;self.cut_reasons['NODE_LIMIT']+=1;break
            self.nodes+=1;child=self.apply(w,a)
            score=self.search(child,team,extra if pending or cleanup else extra-1,depth+1,alpha,beta)
            values.append((score,[copy.deepcopy(a)]+self._last_line,copy.deepcopy(self._last_components)))
            if maximizing:alpha=max(alpha,score)
            else:beta=min(beta,score)
            if beta<=alpha:
                self.alpha_beta_prunes=getattr(self,'alpha_beta_prunes',0)+1
                pruned=True
                break
        if not values:return self.rollout(w,team)
        best=(max if maximizing else min)(values,key=lambda row:(row[0],-len(row[1]) if maximizing else len(row[1])))
        self._last_line=best[1];self._last_components=best[2]
        if key is not None and not pruned and getattr(self,'alpha_beta_prunes',0)==prunes_before and sum(self.cut_reasons.values())==cuts_before:
            table[key]=(best[0],copy.deepcopy(best[1]),copy.deepcopy(best[2]))
            self._transpositions=table
        return best[0]

    def sample_worlds(self,w,actor,count):
        committed=observe(w,actor,ignore_pending=True)
        catalog={uid:{'name':c.printed_name,'suit':c.printed_suit,'rank':c.printed_rank} for uid,c in w.cards.items()}
        belief=HandBelief(committed,catalog)
        base=simulation_world(w)
        keys=[k for k in w.zones if k[0]=='DRAW_PILE' or (k[0]=='HAND' and 'hand' not in committed['players'][k[1]])]
        pool=set(uid for key in keys for uid in w.zones[key])
        if w._agent_pending:
            frame=w.observe(actor)
            for event in frame.get('public_history',[]):
                if event['event_type']=='CARD_REVEAL' and not event.get('cancelled'):
                    data=event.get('data',{});owner=data.get('hand_owner',event.get('source'))
                    if owner in belief.known_hands:
                        belief.known_hands[owner].update(c['uid'] for c in data.get('cards',[]) if c['uid'] in pool)
                if event['status'] not in ('RESOLVING','SUSPENDED') or event['event_type'] not in ('CARD_USE','CARD_RESPONSE'):continue
                pid=event.get('source')
                if pid not in belief.known_hands:continue
                for c in event.get('data',{}).get('subcards',[]):
                    if c['uid'] in pool:belief.known_hands[pid].add(c['uid'])
        hypotheses=belief.select(count,available=pool)
        worlds=[]
        for index,h in enumerate(hypotheses):
            trial=copy.deepcopy(base)
            for key in keys:
                trial.zones[key]=list(h['draw'] if key[0]=='DRAW_PILE' else h['hands'].get(key[1],[]))
            trial.rng.seed(1700+index)
            worlds.append(trial)
        return worlds,belief.report()

    def choose(self,w,actor):
        started=time.perf_counter();self.rollout_cuts=0;self.cut_reasons=Counter();self.alpha_beta_prunes=0;team=w.players[actor].team
        self._transpositions={};self.transposition_hits=0
        actions=w.legal_actions(actor)
        if not actions:raise ValueError('no_legal_actions')
        worlds,belief=self.sample_worlds(w,actor,self.samples)
        groups=defaultdict(list)
        for index,a in enumerate(actions):groups[self.family(w,a)].append((index,a))
        selected=[]
        for group in groups.values():
            ordered=sorted(group,key=lambda ia:self.hint(w,ia[1],team),reverse=True)
            selected.extend(ordered[:self.representatives])
        rows=[]
        # Equal samples and node allowance for every selected family representative.
        for index,a in selected:
            scores=[];nodes=0;cuts=False;plans=[]
            for hypothesis in worlds:
                self.nodes=1;self.cut=False
                baseline=self.components(hypothesis,team)
                trial=self.apply(hypothesis,a)
                scores.append(self.search(trial,team,self.extra_actions))
                plans.append({'sequence':[copy.deepcopy(a)]+copy.deepcopy(self._last_line),
                              'initial_components':baseline,
                              'delta_components':{k:self._last_components[k]-v for k,v in baseline.items()},
                              'final_components':copy.deepcopy(self._last_components),'score':scores[-1]})
                nodes+=self.nodes;cuts|=self.cut
            rows.append({'candidate_index':index,'action':copy.deepcopy(a),'score':sum(scores)/len(scores),
                         'sample_scores':scores,'sample_plans':plans,'plan_length':max(len(p['sequence']) for p in plans),
                         'prior_hint':self.hint(w,a,team),'search_nodes':nodes,'truncated':cuts})
        winner=max(rows,key=lambda r:(r['score'],r['action']['type']=='END_PLAY_PHASE',-r['plan_length'],r['prior_hint'],-r['candidate_index']))
        return copy.deepcopy(winner['action']),{'schema_version':'resource-search/3.2',
           'elapsed_ms':round((time.perf_counter()-started)*1000,2),
           'weights':{'hp':2,'card':1,'enemy_eliminated':100,'ally_eliminated':-120,
                      'terminal':1000000,'enemy_injury_pressure':0,'card_quality':0,'play_opportunity':1.2},
           'samples':self.samples,'extra_actions':self.extra_actions,'max_nodes_per_sample':self.max_nodes,
           'search_settings':self.settings(),'cutoff_reasons':dict(self.cut_reasons),
           'alpha_beta_prunes':self.alpha_beta_prunes,
           'transposition_hits':self.transposition_hits,'plans_are_hypothetical_not_executable_scripts':True,
           'optimality':'BEST_EVALUATED_EXPECTED_SCORE_NOT_GLOBAL_OPTIMUM',
           'selected_candidate_index':winner['candidate_index'],'selected_score':winner['score'],
           'selected_expected_gain':sum(sum(p['delta_components'].values()) for p in winner['sample_plans'])/len(winner['sample_plans']),
           'selected_sample_plans':winner['sample_plans'],
           'family_count':len(groups),'evaluated_families':len(groups),'evaluated_candidates':len(rows),
           'unevaluated_candidates':len(actions)-len(rows),'truncated_candidates':sum(r['truncated'] for r in rows),
           'unfinished_rollout_count':self.rollout_cuts,'hand_belief':belief,
           'rankings':[{k:v for k,v in row.items() if k!='sample_plans'} for row in
                       sorted(rows,key=lambda r:(-r['score'],r['action']['type']!='END_PLAY_PHASE',r['plan_length'],-r['prior_hint'],r['candidate_index']))]}

