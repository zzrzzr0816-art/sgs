"""Small runnable joint-team search, with complete-round fallback and audit.

Prototype: shared public-compatible samples and one common continuation per
joint observation group. Not the report's full resource hypergraph algorithm.
"""
import json
import math
import time
from collections import defaultdict
from .play_policy import choose_action
from .maximum_gain_search import MaximumGainSearch
from .simulation_copy import branch
from world_model.card_models import rule_for


class Interrupted(Exception):pass


def pending(w):
    return bool(w._agent_pending or w.pending_uses or w.pending_skills or w.pending_draws or w.pending_chains or w.resolution_stack)


def value(w,team):
    if w.match_state['ended']:
        return 10000.0 if w.match_state['winner']==team else -10000.0
    total=0.0
    for pid,p in w.players.items():
        if not p.alive:continue
        hand=w.cards_in(pid,'手牌');names=[w.effective(uid,'name',pid) for uid in hand]
        # Each physical card occupies one resource slot, not all its possible uses.
        rescue=any(q.alive and q.team==p.team and q.hp<=1 for q in w.players.values())
        resources=0;counts=defaultdict(int)
        for name in names:
            counts[name]+=1
            if name=='桃':points=(4.0 if rescue else 1.8)/(counts[name]**.5)
            elif name=='闪':points=(.6+2/(max(1,p.hp)+.5))/(counts[name]**.5)
            elif name in ('杀','火杀','雷杀'):points=1.0 if counts[name]==1 else .5
            elif name=='无懈可击':points=1.5/(counts[name]**.5)
            else:points=1.0
            resources+=points
        # Hand overflow is a future loss, not an immediate illegal hand capacity.
        overflow=0
        if w.turn_state['actor']==pid and w._last_phase<4 and 'DISCARD' not in w.turn_state.get('skip_phases',[]):
            overflow=max(0,len(hand)-w.hand_limit(pid))
        # Moving a card into an empty equipment slot retains its material value.
        # Add a small standing-use benefit; otherwise equipping was scored as
        # destroying 0.2 resources and the search repeatedly chose to end play.
        # This is a coarse prior, not a claim that every equipment is equally good.
        from .field_conversion_pressure import EQUIPMENT_VALUE
        equipment=len(w.cards_in(pid,'装备区的牌'))*EQUIPMENT_VALUE
        health=12+6*math.log1p(max(0,p.hp))+2.5*math.log1p(max(0,p.armor))
        total+=(1 if p.team==team else -1)*(health+resources+equipment-overflow)
    from .field_conversion_pressure import pressure_value
    return total+pressure_value(w,team)


class JointSearchPolicy:
    name='joint_search_v1'
    def __init__(self,decision_ms=600,samples=2):
        self.decision_ms=decision_ms;self.samples=samples

    def check(self):
        if time.perf_counter()>=self.deadline:raise Interrupted('deadline')

    def apply(self,w,a):
        self.check();self.nodes+=1
        return branch(w,a)

    def settle(self,w):
        for _ in range(24):
            if w.match_state['ended'] or not pending(w):return w
            self.check()
            for pid in w.seat_order:
                acts=w.legal_actions(pid)
                if acts:
                    a=acts[0] if len(acts)==1 else choose_action(w.observe(pid),acts)[0]
                    w=self.apply(w,a);break
            else:raise Interrupted('unresolved_no_action')
        raise Interrupted('resolution_limit')

    def shortlist(self,obs,actions,limit=4,evaluated=None):
        best,packet=evaluated if evaluated is not None else choose_action(obs,actions)
        rows={r['action_id']:r for r in packet.get('candidates',[])}
        def score(a):
            r=rows.get(a['action_id'],{});v=r.get('score')
            return v if v is not None else -1000
        ranked=sorted(actions,key=score,reverse=True)
        selected=[best]
        # Ending remains an alternative, including when every setup family exists.
        end=next((a for a in actions if a['type']=='END_PLAY_PHASE'),None)
        if end is not None and end not in selected:selected.append(end)
        # Keep one setup action even when its immediate score is low.
        for family in ('EQUIPMENT','酒','ATTACK','CONVERSION_ATTACK'):
            if len(selected)>=limit:break
            for a in ranked:
                facts=rows.get(a['action_id'],{}).get('facts',{})
                name=facts.get('selected_name')
                # Classify by structured card facts, not a heuristic term name
                # that another projection pass can replace.
                materials=facts.get('selected_cards',[])
                category=materials[0].get('card',{}).get('category') if len(materials)==1 else None
                equipment=(a['type']=='USE_CARD' and category in ('武器','防具','坐骑（+1）','坐骑（-1）','宝物'))
                match=(family=='酒' and name=='酒' or family=='EQUIPMENT' and equipment
                       or family=='ATTACK' and a['type']=='USE_CARD' and name in ('杀','火杀','雷杀')
                       or family=='CONVERSION_ATTACK' and a['type']!='USE_CARD' and name in ('杀','火杀','雷杀'))
                if match and a not in selected:selected.append(a);break
        for a in ranked:
            if a not in selected:selected.append(a)
            if len(selected)>=limit:break
        return selected[:limit],best

    @staticmethod
    def unvalued_future(packet,action_id):
        row=next((r for r in packet.get('candidates',[]) if r['action_id']==action_id),{})
        name=row.get('facts',{}).get('selected_name')
        try:delayed=rule_for(name).get('delayed') if name else None
        except KeyError:delayed=None
        return bool(delayed or row.get('unprojected_skill_nodes'))

    def continuation(self,worlds,team):
        groups=defaultdict(list)
        for w in worlds:
            if w.match_state['ended'] or w.phase_state['phase']!='PLAY' or w.turn_state['actor'] is None:
                groups[('LEAF',len(groups))].append(w);continue
            actor=w.turn_state['actor']
            if w.players[actor].team!=team:groups[('LEAF',len(groups))].append(w);continue
            # Includes both allied hands under the current shared-hand profile.
            key=json.dumps(w.observe(actor),sort_keys=True,ensure_ascii=False,separators=(',',':'))
            groups[key].append(w)
        sums=0;all_winning=True
        for key,group in groups.items():
            if isinstance(key,tuple):
                sums+=sum(value(w,team) for w in group)
                all_winning&=all(w.match_state['ended'] and w.match_state['winner']==team for w in group)
                continue
            self.check();w=group[0];actor=w.turn_state['actor'];actions=w.legal_actions(actor)
            options,_=self.shortlist(w.observe(actor),actions,3)
            scores=[]
            for a in options:
                leaves=[self.settle(self.apply(s,a)) for s in group]
                scores.append((sum(value(s,team) for s in leaves),
                               all(s.match_state['ended'] and s.match_state['winner']==team for s in leaves)))
            best=max(scores);sums+=best[0];all_winning&=best[1]
        return sums/len(worlds),all_winning

    def choose(self,w,actor,actions):
        start=time.perf_counter();self.deadline=start+self.decision_ms/1000;self.nodes=0
        obs=w.observe(actor);fallback,base_report=choose_action(obs,actions)
        report=dict(policy=self.name,mode='BASELINE_RESPONSE',selected_action_id=fallback['action_id'],
            baseline_action_id=fallback['action_id'],rankings=[],nodes=0,completed_round=False,completed_depth=0)
        active=(obs['phase']['phase']=='PLAY' and not pending(w) and any(a['type']=='END_PLAY_PHASE' for a in actions))
        if active:
            completed_rows=[];completed_depth=0
            try:
                candidates,_=self.shortlist(obs,actions,evaluated=(fallback,base_report))
                report.update(legal_candidate_count=len(actions),searched_candidate_count=len(candidates))
                self.check()
                worlds,_=MaximumGainSearch(samples=self.samples).scenarios(w,actor)
                team=w.players[actor].team;baseline=sum(value(s,team) for s in worlds)/len(worlds)
                rows=[];children=[]
                for a in candidates:
                    next_worlds=[self.settle(self.apply(s,a)) for s in worlds]
                    children.append((a,next_worlds))
                    rows.append(dict(action_id=a['action_id'],type=a['type'],parameters=a['parameters'],
                        score=round(sum(value(s,team) for s in next_worlds)/len(worlds)-baseline,4),
                        all_sample_terminal_win=all(s.match_state['ended'] and s.match_state['winner']==team for s in next_worlds)))
                # Save an equal-depth comparison of EVERY shortlisted root.
                # A later timeout must not discard this for the old heuristic.
                completed_rows=rows;completed_depth=1
                rows=[]
                for a,next_worlds in children:
                    leaf_value,terminal_win=self.continuation(next_worlds,team)
                    score=leaf_value-baseline
                    rows.append(dict(action_id=a['action_id'],type=a['type'],parameters=a['parameters'],score=round(score,4),all_sample_terminal_win=terminal_win))
                completed_rows=rows;completed_depth=2
            except (Interrupted,ValueError) as exc:
                report.update(stop_reason=str(exc))
                if not completed_rows:report['mode']='BASELINE_INCOMPLETE_SEARCH'
            if completed_rows:
                winner=max(completed_rows,key=lambda r:(r['score'],
                    r['type']=='END_PLAY_PHASE' and r['score']<=0 and not r['all_sample_terminal_win'],
                    r['action_id']==fallback['action_id']))
                report.update(mode='SHARED_SAMPLE_TWO_ACTION_SEARCH' if completed_depth==2 else 'SHARED_SAMPLE_ONE_ACTION_SEARCH',
                    completed_round=True,completed_depth=completed_depth,rankings=sorted(completed_rows,key=lambda r:-r['score']),selected_action_id=fallback['action_id'])
                # The short leaf currently has no valuation for future judgment
                # or unprojected skill effects. Do not veto the existing
                # conditional policy using a score known to omit its benefit.
                if (winner['action_id']!=fallback['action_id'] and not winner['all_sample_terminal_win']
                        and completed_depth==1):
                    # One action cannot price a setup followed by using newly
                    # drawn cards, wine, or a skill combination. Preserve the
                    # conditional policy unless a sampled terminal win is proven.
                    report.update(mode='BASELINE_SHALLOW_UNCERTAINTY',completed_round=False,
                                  stop_reason='one_action_horizon_cannot_veto_nonterminal_plan',search_round_finished=True)
                elif (winner['action_id']!=fallback['action_id'] and not winner['all_sample_terminal_win']
                        and self.unvalued_future(base_report,fallback['action_id'])):
                    report.update(mode='BASELINE_UNVALUED_FUTURE_EFFECT',completed_round=False,
                                  stop_reason='leaf_value_omits_delayed_or_unprojected_skill_effect',search_round_finished=True)
                else:
                    fallback=next(a for a in actions if a['action_id']==winner['action_id'])
                    report['selected_action_id']=fallback['action_id']
        report.update(nodes=self.nodes,elapsed_ms=round((time.perf_counter()-start)*1000,2),
            budget_ms=self.decision_ms,changed=report['selected_action_id']!=report['baseline_action_id'])
        return fallback,report
