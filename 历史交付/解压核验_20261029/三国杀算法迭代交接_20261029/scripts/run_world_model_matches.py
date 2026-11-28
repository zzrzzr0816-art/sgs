"""Three full matches via the unified agent boundary, with durable step logs."""
import argparse
from dataclasses import asdict,replace
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model import GameWorld
from decision_engine.model_policy import AIConfig,ChatProvider,AIError
from decision_engine.world_agent import WorldModelAgent,packet
from scripts.benchmark_world_models import transport


def create_world(seed,reactive,ally='标/虎/张飞'):
    return GameWorld(['标/虎/张飞',reactive,'标/虎/赵云',ally],seed=seed)


def summarize(report):
    attempts=[x for x in report['steps'] if x['driver']=='MODEL']
    modeled=[x for x in attempts if 'input_to_action_ms' in x]
    times=sorted(x['input_to_action_ms'] for x in modeled)
    return {'model_calls':len(attempts),'successful_model_calls':len(modeled),'failed_model_calls':len(attempts)-len(modeled),'steps':len(report['steps']),
            'model_time_seconds':round(sum(times)/1000,3),
            'median_seconds':round(statistics.median(times)/1000,3) if times else None,
            'p95_seconds':round(times[min(len(times)-1,int(.95*len(times)))]/1000,3) if times else None,
            'max_seconds':round(max(times)/1000,3) if times else None,
            'total_tokens':sum(x.get('provider',{}).get('usage',x.get('failed_usage',{})).get('total_tokens',0) for x in attempts),
            'failed_time_seconds':round(sum(x.get('failed_elapsed_ms',0) for x in attempts)/1000,3)}


def run(mode,config,args):
    output=ROOT/'模拟日志'/args.output
    output.mkdir(parents=True,exist_ok=True)
    path=output/(mode+'.json')
    prior=json.loads(path.read_text(encoding='utf8')) if path.exists() else None
    if prior and not args.resume: raise RuntimeError('Existing mode report; refusing duplicate paid run')
    if prior and prior['status']=='COMPLETED': return prior
    w=create_world(args.seed,args.reactive,args.ally)
    cfg=replace(config,max_calls=args.max_calls,reasoning_effort='low' if mode=='low' else 'high',
                timeout_seconds=args.timeout,reasoning_timeout_seconds=args.timeout,realtime_actions=False)
    agent=WorldModelAgent(ChatProvider(cfg,transport(cfg,direct=True)),mode,max_output_tokens=args.max_output_tokens)
    report={'mode':mode,'model':cfg.model,'seed':args.seed,'templates':w.initial_templates,
            'template_versions':w.template_versions,'profile':w.PROFILE,
            'transport':'Direct HTTPS with TLS certificate verification; system proxy handshake failed in original run.',
            'scope':'Full golden-deck match. All four players use same model mode. Single legal actions auto-execute; every real choice uses model. No heuristic fallback. Resumptions retain failures and the original game state.',
            'max_model_calls':args.max_calls,'status':'RUNNING','steps':[]}
    previous_wall=0
    if prior:
        for command in prior['commands']: w.command(command['operation'],**command['arguments'])
        if w.digest()!=prior['final_digest']: raise RuntimeError('Resume digest differs')
        report=prior; previous_wall=prior['wall_seconds']
        report['scope']='Full golden-deck match. Model decisions only; single legal actions auto-execute. No heuristic fallback. Resumed from recorded state after a failed attempt; all failures retained.'
        report.setdefault('failure_history',[]).append({'error':prior.get('error'),'summary':prior['summary']})
        report['status']='RUNNING'; report.pop('error',None)
        report.pop('billing_stop',None)
        agent.provider.calls=sum(x['driver']=='MODEL' for x in report['steps'])
    report.setdefault('segments',[]).append({'starts_at_step':len(report['steps'])+1,
        'max_output_tokens':args.max_output_tokens,'timeout_seconds':args.timeout,'resumed':bool(prior)})
    started=time.perf_counter()
    def save():
        report.update(summary=summarize(report),match=dict(w.match_state),turns=w.turn_state['number'],
                      wall_seconds=round(previous_wall+time.perf_counter()-started,3))
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    save()
    try:
        for step in range(len(report['steps']),args.max_steps):
            if w.match_state['ended']: break
            tick=time.perf_counter(); selected_player=None
            # Simultaneous-click windows need a recorded input schedule; no hidden priority rule is invented.
            for pid in w.seat_order:
                actions=w.legal_actions(pid)
                if actions: selected_player=pid; break
            if selected_player is None: raise RuntimeError('Nonterminal world has no legal action')
            legal_ms=(time.perf_counter()-tick)*1000
            tick=time.perf_counter(); obs=w.observe(selected_player); observe_ms=(time.perf_counter()-tick)*1000
            row={'number':step+1,'actor':selected_player,'turn':w.turn_state['number'],'phase':w.phase_state['phase'],
                 'candidate_count':len(actions),'legal_generation_ms':round(legal_ms,2),'observe_ms':round(observe_ms,2),
                 'observation':obs,'legal_actions':actions}
            if len(actions)==1:
                row['driver']='ONLY_LEGAL_ACTION'; action=actions[0]
            else:
                row['driver']='MODEL'
                print(mode,'request',agent.provider.calls+1,'turn',w.turn_state['number'],selected_player,'choices',len(actions),flush=True)
                tick=time.perf_counter()
                try:
                    action=agent.choose(obs,actions); row.update(agent.last_result)
                except Exception as exc:
                    row.update(error=str(exc) if isinstance(exc,AIError) else type(exc).__name__,
                               failed_elapsed_ms=round((time.perf_counter()-tick)*1000,2))
                    if row['error']=='model_output_incomplete':
                        row['failed_usage']=getattr(agent.provider,'last_usage',{})
                    failures=[f for f in agent.provider.failures if f.get('request_number')==agent.provider.calls]
                    if failures: row['provider_failure']=failures[-1]
                    report['steps'].append(row); save(); raise
                row['input_sha256']=hashlib.sha256(json.dumps(packet(obs,actions),ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            tick=time.perf_counter(); result=w.step(action)
            row.update(action=action,result=result,step_ms=round((time.perf_counter()-tick)*1000,2))
            report['steps'].append(row); save()
            if row['driver']=='MODEL': print(mode,'chosen',action['type'],row['reason_short'],'seconds',row['input_to_action_ms']/1000,flush=True)
        if not w.match_state['ended']: raise RuntimeError('Safety bound reached before match end')
        tick=time.perf_counter(); replay=w.replay()
        report['replay_seconds']=round(time.perf_counter()-tick,3)
        report['replay_equal']=w.digest()==replay.digest()
        if not report['replay_equal']: raise RuntimeError('Replay mismatch')
        report['status']='COMPLETED'
    except Exception as exc:
        report['status']='INCOMPLETE'; report['error']=str(exc) if isinstance(exc,(AIError,RuntimeError)) else type(exc).__name__
        print(mode,'STOP',report['error'],flush=True)
    report['commands']=w.commands
    report['events']=[asdict(e) for e in w.events]
    report['final_digest']=w.digest()
    report['retaliation_events']=[{'event_id':e.event_id,'parent_event':e.parent_event,'source':e.source,'target':e.target,'skill':e.skill,'amount':e.payload.get('final_amount'),
                                  'nature':e.payload.get('nature')} for e in w.events if e.event_type=='DAMAGE' and e.skill]
    save(); print(mode,report['status'],json.dumps(report['summary']),flush=True)
    return report


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true'); parser.add_argument('--seed',type=int,default=17)
    parser.add_argument('--reactive',default='神话/风/张角'); parser.add_argument('--max-calls',type=int,default=160)
    parser.add_argument('--ally',default='标/虎/张飞')
    parser.add_argument('--max-steps',type=int,default=1600); parser.add_argument('--output',default='张角不思考完整对局')
    parser.add_argument('--mode',choices=['fast','low'],default='fast'); parser.add_argument('--resume',action='store_true')
    parser.add_argument('--max-output-tokens',type=int,default=512); parser.add_argument('--timeout',type=int,default=300)
    args=parser.parse_args()
    if not args.live: raise RuntimeError('Use --live for explicitly requested live matches')
    config=AIConfig.from_env(max_calls=args.max_calls)
    for mode in [args.mode]:
        report=run(mode,config,args)
        if report.get('error')=='provider_http_402': break


if __name__=='__main__': main()
