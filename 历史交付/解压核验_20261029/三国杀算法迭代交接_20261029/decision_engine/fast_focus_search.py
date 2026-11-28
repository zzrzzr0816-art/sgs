"""Short, public-information search with low-HP enemy focus priority."""
import copy
import time
import traceback
from collections import Counter
from .aggressive_resource_search import AggressiveResourceSearch
from .transfer_plans import active_transfer_options
from .transfer_plans import structural_gain
from .simulation_copy import simulation_world
from world_model.agent_api import candidates,action,probe,encoded


class FastFocusSearch(AggressiveResourceSearch):
    def components(self,w,team):
        result=super().components(w,team)
        owner=w.turn_state['actor']
        excess=0
        if owner and w.players[owner].alive and w.phase_state['phase']=='PLAY' and 'DISCARD' not in w.turn_state.get('skip_phases',[]):
            excess=max(0,len(w.cards_in(owner,'手牌'))-w.hand_limit(owner))
        result['discard_projection']=-self.side(w,owner,team)*excess if owner else 0
        return result

    def hint(self,w,a,team):
        # Compare ending and continuing on the same discard endpoint. Ending
        # itself is not a loss that drinking a useless Wine can avoid.
        if a['type']=='END_PLAY_PHASE':return 0.0
        return super().hint(w,a,team)

    def root_actions(self,w,actor):
        if self.pending(w) or w._agent_pending:return w.legal_actions(actor)
        trial=simulation_world(w);result=[];seen=set()
        for kind,operation,args in candidates(w,actor,active_options=active_transfer_options(w,actor)):
            key=encoded((operation,args))
            if key in seen:continue
            seen.add(key)
            if operation=='_agent_dying_pass' or probe(trial,operation,args):
                result.append(action(w,actor,kind,operation,args))
        return result

    def __init__(self,decision_ms=1000,max_root_candidates=6,**kwargs):
        defaults=dict(samples=1,extra_actions=0,max_nodes=24,representatives=1,beam=2)
        defaults.update(kwargs)
        super().__init__(**defaults)
        if decision_ms<=0 or max_root_candidates<1:raise ValueError('positive fast budgets required')
        self.decision_ms=decision_ms;self.max_root_candidates=max_root_candidates

    def settings(self):
        return dict(super().settings(),decision_ms=self.decision_ms,max_root_candidates=self.max_root_candidates,
                    target_priority='LOW_HP_LIVING_ENEMY',mode='FAST_FOCUS',candidate_policy='RECIPIENT_PLANS_1.2')

    def focus(self,w,a,team):
        def damaging(effects):
            return any(e['op']=='DAMAGE' or (e['op']=='JUDGE_BRANCH' and
                any(damaging(b['effects']) for b in e['branches'])) for e in effects)
        if not damaging(self.effects(w,a)):return 0.0
        p=a['parameters'];answer=p.get('answer') if isinstance(p.get('answer'),dict) else {}
        targets=p.get('targets') or [p.get('target') or answer.get('target')]
        return max((3/max(1,w.players[t].hp) for t in targets
                    if t in w.players and w.players[t].alive and self.side(w,t,team)==-1),default=0.0)

    def choose(self,w,actor):
        started=time.perf_counter();team=w.players[actor].team
        actions=self.root_actions(w,actor)
        if not actions:raise ValueError('no_legal_actions')
        self.cut_reasons=Counter();self.rollout_cuts=0;self.alpha_beta_prunes=0
        self._transpositions={};self.transposition_hits=0
        # All hints use public properties. They are strategy estimates, not rules.
        hints={i:self.hint(w,a,team) for i,a in enumerate(actions)}
        focus={i:self.focus(w,a,team) for i,a in enumerate(actions)}
        order=sorted(range(len(actions)),key=lambda i:(hints[i]+focus[i],focus[i],-i),reverse=True)
        selected=[];families=set()
        for i in order:
            family=self.family(w,actions[i])
            if family not in families:selected.append(i);families.add(family)
            if len(selected)>=self.max_root_candidates:break
        for i,a in enumerate(actions):
            if a['type'] in ('PASS','END_PLAY_PHASE') and i not in selected:
                if len(selected)>=self.max_root_candidates:selected.pop()
                selected.append(i)
        rows=[];timed_out=False;belief={};worlds=[]
        self._deadline=started+self.decision_ms/1000
        try:
            self.check_deadline()
            worlds,belief=self.sample_worlds(w,actor,self.samples)
            for i in selected:
                self.check_deadline();a=actions[i];scores=[];plans=[];nodes=0;cut=False
                for hypothesis in worlds:
                    self.check_deadline();self.nodes=1;self.cut=False
                    baseline=self.components(hypothesis,team)
                    extra=self.extra_actions
                    if any(e['op']=='WINE_NEXT_SLASH_BONUS' for e in self.effects(hypothesis,a)):
                        extra=max(extra,1)
                    params=a['parameters'];target=params.get('target')
                    if target in hypothesis.players and self.side(hypothesis,target,team)==-1 and any(e['op']=='TRANSFER_SELECTED' for e in self.effects(hypothesis,a)):
                        if structural_gain(hypothesis,actor,target,params.get('cards',[]))>0:extra=max(extra,1)
                    score=self.search(self.apply(hypothesis,a),team,extra)
                    self.check_deadline()
                    scores.append(score)
                    plans.append({'sequence':[copy.deepcopy(a)]+copy.deepcopy(self._last_line),
                                  'initial_components':baseline,'final_components':copy.deepcopy(self._last_components),
                                  'delta_components':{k:self._last_components[k]-v for k,v in baseline.items()},'score':score})
                    nodes+=self.nodes;cut|=self.cut
                rows.append({'candidate_index':i,'action':copy.deepcopy(a),'score':sum(scores)/len(scores),
                             'sample_scores':scores,'sample_plans':plans,'prior_hint':hints[i],
                             'focus_priority':focus[i],'search_nodes':nodes,'truncated':cut})
        except TimeoutError as exc:
            if str(exc)!='decision_search_budget':raise
            timed_out=True;self.cut_reasons['TIME_LIMIT']+=1
        except Exception as exc:
            traceback.print_exc()
            raise
        finally:self._deadline=None
        if rows:
            winner=max(rows,key=lambda r:(r['score'],r['focus_priority'],r['prior_hint'],
                                         r['action']['type']=='END_PLAY_PHASE',-r['candidate_index']))
            chosen=winner['action'];method='BEST_COMPLETED_SHALLOW_SEARCH'
        else:
            i=order[0];chosen=copy.deepcopy(actions[i]);winner=None;method='PUBLIC_HEURISTIC_FALLBACK'
        completed={self.family(w,r['action']) for r in rows}
        return chosen,{'schema_version':'fast-focus/1.2','elapsed_ms':round((time.perf_counter()-started)*1000,2),
            'candidate_scope':'LEGAL_STRATEGY_SUBSET_WITH_RECIPIENT_TRANSFER_PLANS',
            'weights':{'hp':2,'card':1,'enemy_eliminated':100,'ally_eliminated':-120,'terminal':1000000},
            'search_settings':self.settings(),'decision_method':method,'time_limit_reached':timed_out,
            'time_budget_is_cooperative':True,'cutoff_reasons':dict(self.cut_reasons),
            'selected_candidate_index':actions.index(chosen),'selected_score':winner['score'] if winner else None,
            'selected_expected_gain':sum(sum(p['delta_components'].values()) for p in winner['sample_plans'])/len(winner['sample_plans']) if winner else None,
            'selected_sample_plans':winner['sample_plans'] if winner else [],
            'family_count':len({self.family(w,a) for a in actions}),'evaluated_families':len(completed),
            'evaluated_candidates':len(rows),'unevaluated_candidates':len(actions)-len(rows),
            'truncated_candidates':sum(r['truncated'] for r in rows)+int(timed_out),
            'unfinished_rollout_count':self.rollout_cuts,'hand_belief':belief,
            'plans_are_hypothetical_not_executable_scripts':True,'optimality':'FAST_PRIORITY_NOT_GLOBAL_OPTIMUM',
            'rankings':[{k:v for k,v in r.items() if k!='sample_plans'} for r in sorted(rows,key=lambda r:(-r['score'],-r['focus_priority'],-r['prior_hint']))]}
