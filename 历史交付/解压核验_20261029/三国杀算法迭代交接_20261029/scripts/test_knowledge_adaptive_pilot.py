"""Two fixed decisions; at most eight total requests, no retries or hidden facts."""
from test_ji_background_pilot import *
from decision_engine.adaptive_decision import AdaptiveDecision
from threading import Lock

def run_knowledge_pilot():
    parser=argparse.ArgumentParser();parser.add_argument('--case',choices=['ji','jiao'],default='ji');parser.add_argument('--repeats',type=int,choices=[1,2],default=2);parser.add_argument('--output',default='knowledge_adaptive_20261006');args=parser.parse_args()
    if Path(args.output).name!=args.output:raise ValueError('output must be a directory name')
    out=ROOT/'logs'/args.output;out.mkdir(exist_ok=True)
    if (out/'report.json').exists():raise RuntimeError('report_exists_do_not_repeat_spending')
    cfg=replace(AIConfig.from_env(max_calls=4*args.repeats),knowledge_augmented=True,lean_decisions=True,compact_decisions=True,
        realtime_actions=True,realtime_reasoning=False,hand_utilization_trial=False,review_counterattacks=False,action_budget_seconds=7)
    library=RuleLibrary(ROOT/'generals');report={'model':cfg.model,'max_api_attempts':4*args.repeats,'case_id':args.case,'rows':[],'requests':[],
        'scope':'Two repetitions of the known fatal Qing Shi decision. Fast uses local version-bound knowledge. High/critical risky provisional choice triggers two parallel branches plus one judge. No full search, no automatic retries. Seven-second total deadline; a failed required review yields error, never executes an unreviewed critical provisional choice.'}
    lock=Lock();current_repeat=[0];done_events=[]
    def make_provider(stage,config):
        captured={'stage':stage,'repeat':current_repeat[0]};done=Event()
        with lock:report['requests'].append(captured);done_events.append(done)
        def complete(payload):
            start=time.monotonic();captured['request']={'max_tokens':payload['max_tokens'],'thinking':payload.get('thinking'),'input_chars':sum(len(m['content']) for m in payload['messages'])}
            try:
                timeout=max(.1,min(7,config.timeout_seconds))
                response=requests.post(config.base_url.rstrip('/')+'/chat/completions',json=payload,headers={'Authorization':'Bearer '+config.api_key},timeout=(min(3,timeout),timeout),allow_redirects=False)
                if 300<=response.status_code<400:raise RuntimeError('redirect_rejected')
                captured['http_status']=response.status_code;response.raise_for_status();body=response.json();captured['usage']=deepcopy(body.get('usage',{}));choice=body['choices'][0]
                captured['finish_reason']=choice.get('finish_reason')
                try:captured['returned_json']=json.loads(choice['message'].get('content') or '')
                except ValueError:captured['returned_json']=None
                return body
            except Exception as error:captured['error_type']=type(error).__name__;raise
            finally:captured['elapsed_ms']=round((time.monotonic()-start)*1000);done.set()
        return ChatProvider(config,complete)
    # One shared provisional provider, isolated per-request review providers.
    # The callback creates a separately tracked transport record for each fast call.
    def fast_complete(payload):return make_provider('fast',cfg).completion(payload)
    fast=ModelPolicy(ChatProvider(cfg,fast_complete),library,planning=False,reasoning=False)
    controller=AdaptiveDecision(fast,make_provider,max_calls=4*args.repeats,action_budget_seconds=7)
    case=next(c for c in cases() if c['case_id']=='defend_keep_only_dodge') if args.case=='ji' else json.loads((ROOT/'fixtures/decision_benchmark.json').read_text(encoding='utf-8'))
    def save():(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    for repeat in range(args.repeats):
        current_repeat[0]=repeat;start=time.monotonic();row={'repeat':repeat}
        try:
            action,metadata=controller.choose(case['snapshot'],case['actor'],case['legal_candidates'],[])
            row.update(source=metadata['source'],candidate_id=action['candidate_id'],decision=metadata)
        except Exception as error:row.update(source='error',error=str(error))
        row['elapsed_ms']=round((time.monotonic()-start)*1000)
        row['recommended']=row['source']=='llm' and row.get('candidate_id') in case['recommended']
        row['severe']=row['source']=='llm' and row.get('candidate_id') in case['severe']
        row['valid_within_7s']=row['source']=='llm' and row['elapsed_ms']<=7000
        report['rows'].append(row)
        # Account for late transport results before starting another decision.
        for event in done_events:
            if not event.is_set():event.wait(15)
            if not event.is_set():raise RuntimeError('pending_request_stop_no_overlap')
        report['fast_audit']=deepcopy(fast.audit);report['adaptive_audit']=deepcopy(controller.audit);save()
        print(json.dumps({k:v for k,v in row.items() if k!='decision'}),flush=True)
    report['summary']={'actual_api_attempts':len(report['requests']),'reserved_calls':controller.used_calls,'valid_within_7s':sum(r['valid_within_7s'] for r in report['rows']),
        'recommended':sum(r['recommended'] for r in report['rows']),'severe':sum(r['severe'] for r in report['rows']),
        'paths':[r.get('decision',{}).get('adaptive',{}).get('path') for r in report['rows']]}
    save();print(json.dumps(report['summary']),flush=True)

if __name__=='__main__':run_knowledge_pilot()
