"""Recheck the observed one-HP self-damage mistake under identical information."""
from pathlib import Path
from dataclasses import replace
import json
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.rules import RuleLibrary
from decision_engine.benchmark import run_benchmark
case=json.loads((ROOT/'fixtures/hand_utilization_dying_case.json').read_text(encoding='utf-8'))
library=RuleLibrary(ROOT/'generals');config=AIConfig.from_env(max_calls=1);reports={}
for enabled in (False,True):
 label='new' if enabled else 'baseline'
 reports[label]=run_benchmark(case,lambda:ModelPolicy(ChatProvider(replace(config,hand_utilization_trial=enabled)),library,planning=False,reasoning=False),2)
 (ROOT/'logs/hand_utilization_trial_20261006_final/dying_snapshot.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'rule':label,'metrics':reports[label]['metrics'],'decisions':[r.get('decision') for r in reports[label]['runs']]},ensure_ascii=True),flush=True)
