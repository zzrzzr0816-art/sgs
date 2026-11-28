"""Explicit opt-in live fixed-snapshot runs; default validates the fixture only."""
import argparse
import json
from pathlib import Path
import sys
from dataclasses import replace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.benchmark import run_benchmark
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.rules import RuleLibrary

def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');p.add_argument('--repeats',type=int,default=20)
    p.add_argument('--thinking',action='store_true');p.add_argument('--model');p.add_argument('--output',default='logs/decision_benchmark.json');args=p.parse_args()
    case=json.loads((ROOT/'fixtures/decision_benchmark.json').read_text(encoding='utf-8'))
    if not args.live:
        print(json.dumps({k:case[k] for k in ('case_id','recommended','acceptable','severe','label_status')},ensure_ascii=False));return
    config=replace(AIConfig.from_env(max_calls=1),realtime_reasoning=args.thinking,reasoning_effort='low')
    if args.model:config=replace(config,model=args.model)
    library=RuleLibrary(ROOT/'generals')
    report=run_benchmark(case,lambda:ModelPolicy(ChatProvider(replace(config)),library,planning=False,reasoning=False),args.repeats)
    report['configuration']={'model':config.model,'thinking':args.thinking,'budget_seconds':config.action_budget_seconds}
    path=ROOT/args.output;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report['metrics'],ensure_ascii=False))
if __name__=='__main__':main()
