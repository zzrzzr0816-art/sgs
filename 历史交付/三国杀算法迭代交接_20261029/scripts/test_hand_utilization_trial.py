"""Bounded live comparison of hand-utilization scoring; no secret state in prompts."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.rules import RuleLibrary
from decision_engine.benchmark import run_benchmark
from decision_engine.match_demo import run_match

OUT=ROOT/'logs/hand_utilization_trial_20261006_final';OUT.mkdir(exist_ok=True)
if (OUT/'summary.json').exists():
    (OUT/'schema_failure_initial.json').write_text((OUT/'summary.json').read_text(encoding='utf-8'),encoding='utf-8')
library=RuleLibrary(ROOT/'generals')
config=replace(AIConfig.from_env(max_calls=60),realtime_actions=True,compact_decisions=True,realtime_reasoning=False,review_counterattacks=False)
case=json.loads((ROOT/'fixtures/decision_benchmark.json').read_text(encoding='utf-8'))
summary={'model':config.model,'thinking':False,'action_budget_seconds':config.action_budget_seconds,'fixed_snapshot':{},'matches':[],'scope':'small pilot; two swapped-team matches at one seed, not a win-rate estimate; one-step scoring, not exhaustive topology'}

def save():
    (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')

previous=ROOT/'logs/hand_utilization_trial_20261006_compact_v2/summary.json'
if previous.exists():summary['fixed_snapshot']=json.loads(previous.read_text(encoding='utf-8'))['fixed_snapshot'];save()

for enabled in (() if summary['fixed_snapshot'] else (False,True)):
    label='new' if enabled else 'baseline'
    report=run_benchmark(case,lambda:ModelPolicy(ChatProvider(replace(config,max_calls=1,hand_utilization_trial=enabled)),library,planning=False,reasoning=False),3)
    summary['fixed_snapshot'][label]=report;save()
    print(json.dumps({'stage':'fixed_snapshot','rule':label,'metrics':report['metrics']},ensure_ascii=True),flush=True)
    if report['metrics']['failure_or_fallback_rate']==1:
        raise RuntimeError('all_fixed_decisions_failed_stop_before_match')

class TeamTrialPolicy(ModelPolicy):
    def __init__(self,team):
        super().__init__(ChatProvider(replace(config)),library,planning=False,reasoning=False);self.new_team=team;self.consecutive_failures=0
    def choose(self,state,actor,candidates,public_history=None):
        self.provider.config=replace(self.provider.config,hand_utilization_trial=actor in self.new_team)
        from decision_engine.model_policy import AIError
        if self.consecutive_failures>=3:raise AIError('trial_stopped_after_three_consecutive_fallbacks')
        action,metadata=super().choose(state,actor,candidates,public_history)
        self.consecutive_failures=self.consecutive_failures+1 if metadata['source']=='deadline_fallback' else 0
        return action,metadata

for index,team in enumerate((['P1','P4'],['P2','P3'])):
    policy=TeamTrialPolicy(team)
    def progress(row):
        print(json.dumps({'stage':'match','index':index,'new_team':team,**row},ensure_ascii=True),flush=True)
    report,text=run_match(seed=20261006,max_turns=60,policy=policy,progress=progress)
    (OUT/f'match_{index}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUT/f'match_{index}.md').write_text(text,encoding='utf-8')
    events=report['events'];actions=report['actions']
    metrics={}
    for label,members in [('new',team),('baseline',[p for p in report['initial_state']['players'] if p not in team])]:
        selected=[a for a in actions if a['action']['actor'] in members]
        sources={source:sum(a['decision']['source']==source for a in selected) for source in set(a['decision']['source'] for a in selected)}
        durations=sorted(a['decision']['action_elapsed_ms'] for a in selected if 'action_elapsed_ms' in a['decision'])
        metrics[label]={'sources':sources,'errors':[a['decision'].get('error') for a in selected if a['decision']['source']=='deadline_fallback'],'hp_recovered':sum(e.get('amount',0) for e in events if e['timing_id']=='hp_recovered' and e.get('target') in members),
            'damage_to_enemy':sum(e.get('amount',0) for e in events if e['timing_id']=='damage_after' and e.get('source') in members and e.get('target') not in members),
            'gross_drawn':sum(len(e.get('card_uids',[])) for e in events if e['timing_id']=='cards_drawn' and e.get('actor') in members),
            'hand_limit_discarded':sum(len(e.get('card_uids',[])) for e in events if e['timing_id']=='cards_discarded' and e.get('reason')=='hand_limit' and e.get('actor') in members),
            'p50_ms':durations[(len(durations)-1)//2] if durations else None,'p95_ms':durations[min(len(durations)-1,int(len(durations)*.95))] if durations else None}
    row={'index':index,'new_team':team,'winner':report['winning_team'],'status':report['status'],'stop_reason':report['stop_reason'],'calls':policy.provider.calls,'turns':report['turn_count'],'metrics':metrics}
    summary['matches'].append(row);save();print(json.dumps({'stage':'match_complete',**row},ensure_ascii=True),flush=True)
