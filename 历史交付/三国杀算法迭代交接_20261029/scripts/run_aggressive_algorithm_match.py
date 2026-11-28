"""Full-match smoke test of the temporary algorithm, without API access."""
from dataclasses import asdict
import json
from pathlib import Path
import statistics
import sys
import time
import argparse

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model import GameWorld
from decision_engine.aggressive_resource_search import AggressiveResourceSearch
from decision_engine.fast_focus_search import FastFocusSearch


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',default='模拟日志/纯算法大预算对局_20261008')
    parser.add_argument('--seed',type=int,default=13)
    parser.add_argument('--lineup',nargs=4,default=['标/虎/张飞','神话/风/张角','标/虎/赵云','标/主/孙权'],
                        metavar='TEMPLATE',help='P1 P2 P3 P4; teams remain P1/P4 and P2/P3')
    parser.add_argument('--mode',choices=['fast','deep'],default='fast')
    parser.add_argument('--decision-ms',type=int,default=1000)
    parser.add_argument('--nodes',type=int)
    parser.add_argument('--samples',type=int)
    parser.add_argument('--extra-actions',type=int)
    parser.add_argument('--representatives',type=int)
    parser.add_argument('--beam',type=int)
    args=parser.parse_args()
    output=ROOT/args.output
    output.mkdir(parents=True,exist_ok=True)
    path=output/'对局.json'
    prior=json.loads(path.read_text(encoding='utf8')) if path.exists() else None
    if prior and prior['status']=='COMPLETED':raise RuntimeError('Already complete; refusing duplicate run')
    w=GameWorld(args.lineup,seed=args.seed)
    overrides={k:v for k,v in dict(samples=args.samples,extra_actions=args.extra_actions,max_nodes=args.nodes,
                                  representatives=args.representatives,beam=args.beam).items() if v is not None}
    algo=FastFocusSearch(decision_ms=args.decision_ms,**overrides) if args.mode=='fast' else AggressiveResourceSearch(**overrides)
    report={'status':'RUNNING','model_calls':0,'seed':args.seed,'templates':w.initial_templates,
            'settings':dict(algo.settings(),hp_weight=2,card_weight=1,turn_limit=40),
            'scope':'Public hand posterior; elimination priority; next action and discard projection; bounded search',
            'steps':[]}
    started=time.perf_counter()
    if prior:
        if prior['seed']!=args.seed or prior['settings']!=report['settings'] or prior['templates']!=report['templates']:
            raise RuntimeError('Resume seed/settings/lineup differ; use a new output directory')
        for row in prior['steps']:w.step(row['action'])
        report['steps']=prior['steps']
        report['budget_change_after_step']=len(prior['steps'])
        report['prior_wall_seconds']=prior.get('total_wall_seconds',prior.get('wall_seconds',0))
        report['performance_resume_segments']=prior.get('performance_resume_segments',[])+[
            {'after_step':len(prior['steps']),'implementation':'readonly rules, disposable copies, lazy legality, settled cache'}]
    def save():
        report.update(match=dict(w.match_state),turns=w.turn_state['number'],wall_seconds=round(time.perf_counter()-started,3))
        report['total_wall_seconds']=round(report.get('prior_wall_seconds',0)+report['wall_seconds'],3)
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    try:
        for i in range(len(report['steps']),1600):
            if w.match_state['ended']:break
            if w.turn_state['number']>40:
                report['status']='TURN_LIMIT';report['error']='No winner after 40 turns';break
            for pid in w.seat_order:
                actions=algo.root_actions(w,pid) if isinstance(algo,FastFocusSearch) else w.legal_actions(pid)
                if actions:break
            else:raise RuntimeError('No legal action in nonterminal state')
            row={'number':i+1,'actor':pid,'turn':w.turn_state['number'],'phase':w.phase_state['phase'],
                 'candidate_count':len(actions),'observation':w.observe(pid),'legal_actions':actions,
                 'candidate_scope':'LEGAL_STRATEGY_SUBSET' if isinstance(algo,FastFocusSearch) else 'ALL_LEGAL_ACTIONS'}
            if len(actions)==1:
                action=actions[0];row['driver']='ONLY_LEGAL_ACTION'
            else:
                print('choose',i+1,'turn',w.turn_state['number'],pid,'candidates',len(actions),flush=True)
                action,details=algo.choose(w,pid)
                row.update(driver='ALGORITHM',evaluation=details)
                print('chosen',action['type'],'ms',details['elapsed_ms'],'truncated',details['truncated_candidates'],flush=True)
            row['action']=action
            row['result']=w.step(action)
            report['steps'].append(row)
            if i%10==0:save()
        if not w.match_state['ended'] and report['status']!='TURN_LIMIT':raise RuntimeError('1600 action safety bound reached')
        report['replay_equal']=w.digest()==w.replay().digest()
        if not report['replay_equal']:raise RuntimeError('Replay mismatch')
        if w.match_state['ended']:report['status']='COMPLETED'
    except Exception as exc:
        report['status']='INCOMPLETE';report['error']=str(exc)
        raise
    finally:
        report['events']=[asdict(e) for e in w.events];report['commands']=w.commands
        report['final_digest']=w.digest()
        decisions=[s for s in report['steps'] if s['driver']=='ALGORITHM']
        times=[s['evaluation']['elapsed_ms'] for s in decisions]
        report['summary']={'executed_actions':len(report['steps']),'algorithm_decisions':len(decisions),
           'median_ms':statistics.median(times) if times else None,'max_ms':max(times) if times else None,
           'truncated_decisions':sum(bool(s['evaluation']['truncated_candidates']) for s in decisions)}
        save();print(report['status'],json.dumps(report['summary']),flush=True)


if __name__=='__main__':main()

