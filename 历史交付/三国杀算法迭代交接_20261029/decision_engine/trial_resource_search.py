"""Temporary resource-search experiment; no model calls or character AI scripts."""
import copy
import random
import time


class TrialResourceSearch:
    def __init__(self, samples=1, extra_actions=1, max_nodes=1200, max_seconds=None):
        self.samples=samples
        self.extra_actions=extra_actions
        self.max_nodes=max_nodes
        self.nodes=0
        self.truncated=False
        self.max_seconds=max_seconds
        self.deadline=float('inf')

    def value(self,w,team):
        # Terminal outcome takes precedence; otherwise precisely 1 HP = 2 cards.
        terminal=0
        if w.match_state['ended']:
            terminal=1 if w.match_state['winner']==team else -1
        resource=0
        for pid,p in w.players.items():
            cards=sum(len(v) for (zone,owner,_),v in w.zones.items()
                      if owner==pid and zone in ('HAND','EQUIPMENT','SPECIAL_ZONE'))
            resource+=(1 if p.team==team else -1)*(2*max(0,p.hp)+cards)
        return terminal*1000000+resource

    def sample(self,w,actor,seed):
        trial=copy.deepcopy(w)
        team=w.players[actor].team
        keys=[k for k in trial.zones if k[0]=='DRAW_PILE' or
              (k[0]=='HAND' and trial.players[k[1]].team!=team)]
        sizes=[len(trial.zones[k]) for k in keys]
        unseen=sorted(uid for k in keys for uid in trial.zones[k])
        rng=random.Random(seed);rng.shuffle(unseen)
        offset=0
        for k,size in zip(keys,sizes):
            trial.zones[k]=unseen[offset:offset+size];offset+=size
        trial.rng.seed(seed)
        return trial

    def actions(self,w):
        # Explicit fixed input schedule for simultaneous response windows.
        for pid in w.seat_order:
            options=w.legal_actions(pid)
            if options:return pid,options
        return None,[]

    def pending(self,w):
        return bool(w._agent_pending or w.resolution_stack or w.pending_chains or
                    w.pending_uses or w.pending_skills)

    def search(self,w,team,extra,depth=0):
        if w.match_state['ended']:return self.value(w,team)
        if self.nodes>=self.max_nodes or depth>=24 or time.perf_counter()>=self.deadline:
            self.truncated=True
            return self.value(w,team)
        pending=self.pending(w)
        if not pending and (extra<=0 or w.phase_state['phase']!='PLAY'):
            return self.value(w,team)
        pid,options=self.actions(w)
        if not options:return self.value(w,team)
        values=[]
        for a in options:
            if self.nodes>=self.max_nodes or time.perf_counter()>=self.deadline:
                self.truncated=True;break
            child=copy.deepcopy(w);self.nodes+=1
            child.step(a)
            if not pending and a['type']=='END_PLAY_PHASE':v=self.value(child,team)
            else:v=self.search(child,team,extra if pending else extra-1,depth+1)
            values.append(v)
        if not values:return self.value(w,team)
        return (max if w.players[pid].team==team else min)(values)

    def choose(self,w,actor):
        started=time.perf_counter();team=w.players[actor].team
        self.deadline=started+self.max_seconds if self.max_seconds else float('inf')
        options=w.legal_actions(actor)
        if not options:raise ValueError('no_legal_actions')
        rows=[]
        ordered=sorted(enumerate(options),key=lambda pair:(pair[1]['type'] not in ('PASS','END_PLAY_PHASE'),
                       pair[1]['type']=='ACTIVATE_SKILL',pair[0]))
        for index,a in ordered:
            if rows and time.perf_counter()>=self.deadline:break
            scores=[];nodes=0;truncated=False
            for sample_index in range(self.samples):
                self.nodes=0;self.truncated=False
                trial=self.sample(w,actor,1700+sample_index)
                # Root legal action must remain canonical after determinization.
                trial.step(a);self.nodes+=1
                scores.append(self.search(trial,team,self.extra_actions))
                nodes+=self.nodes;truncated|=self.truncated
            rows.append({'candidate_index':index,'action':copy.deepcopy(a),
                         'score':sum(scores)/len(scores),'sample_scores':scores,
                         'search_nodes':nodes,'truncated':truncated})
        winner=max(rows,key=lambda x:(x['score'],-x['candidate_index']))
        return copy.deepcopy(winner['action']),{'elapsed_ms':round((time.perf_counter()-started)*1000,2),
                   'weight':{'hp':2,'owned_card':1,'terminal_win':1000000},
                   'samples':self.samples,'extra_actions':self.extra_actions,
                   'max_seconds':self.max_seconds,'unevaluated_candidates':len(options)-len(rows),
                   'rankings':sorted(rows,key=lambda x:(-x['score'],x['candidate_index'])),
                   'truncated_candidates':sum(x['truncated'] for x in rows)}
