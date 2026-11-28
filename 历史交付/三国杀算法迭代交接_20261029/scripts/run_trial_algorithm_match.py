"""Full-match smoke test of the temporary algorithm, without API access."""
from dataclasses import asdict
import json
from pathlib import Path
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.run_world_model_matches import create_world
from decision_engine.trial_resource_search import TrialResourceSearch


def main():
    output=ROOT/'模拟日志/纯算法完整对局_20261008'
    output.mkdir(parents=True,exist_ok=True)
    path=output/'对局.json'
    prior=json.loads(path.read_text(encoding='utf8')) if path.exists() else None
    if prior and prior['status']=='COMPLETED':raise RuntimeError('Already complete; refusing duplicate run')
    w=create_world(13,'神话/风/张角','标/主/孙权')
    algo=TrialResourceSearch(samples=1,extra_actions=0,max_nodes=12,max_seconds=3)
    report={'status':'RUNNING','model_calls':0,'seed':13,'templates':w.initial_templates,
            'settings':{'hp_weight':2,'card_weight':1,'samples':1,'extra_actions':0,'max_nodes_per_candidate':12,'decision_budget_seconds':3,'turn_limit':40},
            'scope':'Bounded resource algorithm; no next-turn opportunity valuation yet; truncation explicit',
            'steps':[]}
    started=time.perf_counter()
    if prior:
        for row in prior['steps']:w.step(row['action'])
        report['steps']=prior['steps']
        report['budget_change_after_step']=len(prior['steps'])
        report['prior_wall_seconds']=prior.get('wall_seconds',0)
    def save():
        report.update(match=dict(w.match_state),turns=w.turn_state['number'],wall_seconds=round(time.perf_counter()-started,3))
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    try:
        for i in range(len(report['steps']),1600):
            if w.match_state['ended']:break
            if w.turn_state['number']>40:
                report['status']='TURN_LIMIT';report['error']='No winner after 40 turns';break
            for pid in w.seat_order:
                actions=w.legal_actions(pid)
                if actions:break
            else:raise RuntimeError('No legal action in nonterminal state')
            row={'number':i+1,'actor':pid,'turn':w.turn_state['number'],'phase':w.phase_state['phase'],
                 'candidate_count':len(actions),'observation':w.observe(pid),'legal_actions':actions}
            if len(actions)==1:
                action=actions[0];row['driver']='ONLY_LEGAL_ACTION'
            else:
                print('choose',i+1,'turn',w.turn_state['number'],pid,'candidates',len(actions),flush=True)
                action,details=algo.choose(w,pid)
                row.update(driver='ALGORITHM',evaluation=details)
                print('chosen',action['type'],'ms',details['elapsed_ms'],'truncated',details['truncated_candidates'],flush=True)
            row['action']=action
            row['result']=w.step(action)
            report['steps'].append(row);save()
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
