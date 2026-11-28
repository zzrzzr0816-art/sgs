"""At most six API calls; focused low reasoning vs verified prior full-route data."""
from test_ji_background_pilot import *

def run_single_window():
    parser=argparse.ArgumentParser();parser.add_argument('--thinking',choices=['low','off'],default='low');parser.add_argument('--case');parser.add_argument('--output',default='ji_single_window_20261006');args=parser.parse_args()
    if Path(args.output).name!=args.output:raise ValueError('output must be a directory name')
    fixtures=cases()
    if args.case:fixtures=[c for c in fixtures if c['case_id']==args.case]
    if not fixtures:raise ValueError('unknown_case')
    out=ROOT/'logs'/args.output;out.mkdir(exist_ok=True)
    if (out/'report.json').exists():raise RuntimeError('report_exists_do_not_repeat_spending')
    base=AIConfig.from_env(max_calls=1);library=RuleLibrary(ROOT/'generals')
    report={'model':base.model,'maximum_api_calls':3*len(fixtures),'background':[],'rows':[],
            'configuration':{'scope':'one current Qing Shi window','thinking':args.thinking,'generation_cap':2048 if args.thinking=='low' else 500,'request_timeout_s':20,'foreground_budget_s':7},
            'scope':'Two fixed windows, one background job each, two foreground choices each. Offline prewarming; not an opponent-turn scheduling or winrate test. No automatic retries.'}
    def save():(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    for case in fixtures:
        captured={};done=Event()
        cfg=replace(base,reasoning_effort='low',reasoning_max_tokens=2048,max_output_tokens=500,reasoning_timeout_seconds=20,timeout_seconds=20)
        # Reuse the verified TLS transport, with this experiment's explicit timeout.
        def complete(payload,cfg=cfg,captured=captured,done=done):
            start=time.monotonic()
            captured['request']={'max_tokens':payload['max_tokens'],'thinking':payload.get('thinking'),'reasoning_effort':payload.get('reasoning_effort'),'input_chars':sum(len(m['content']) for m in payload['messages'])}
            try:
                response=requests.post(cfg.base_url.rstrip('/')+'/chat/completions',json=payload,headers={'Authorization':'Bearer '+cfg.api_key},timeout=(8,20),allow_redirects=False)
                if 300<=response.status_code<400:raise RuntimeError('redirect_rejected')
                captured['http_status']=response.status_code
                response.raise_for_status();body=response.json();captured['usage']=deepcopy(body.get('usage',{}));choice=body['choices'][0]
                captured['finish_reason']=choice.get('finish_reason');captured['reasoning_observed']=bool(choice['message'].get('reasoning_content'))
                try:captured['returned_json']=json.loads(choice['message'].get('content') or '')
                except ValueError:captured['returned_json']=None
                return body
            except Exception as error:captured['error_type']=type(error).__name__;raise
            finally:captured['elapsed_ms']=round((time.monotonic()-start)*1000);done.set()
        bg=BackgroundRoutes(ChatProvider(cfg,complete),library,max_age_seconds=60,analysis_scope='next_window',reasoning=args.thinking=='low')
        bg.prepare(case['snapshot'],case['actor']);bg.last_thread.join(30)
        if bg.last_thread.is_alive():raise RuntimeError('pending_background_stop')
        report['background'].append({'case_id':case['case_id'],'audit':deepcopy(bg.audit),'provider_observation':deepcopy(captured)});save()
        print(json.dumps({'case_id':case['case_id'],'background_status':bg.audit[-1]['status'],'background_elapsed_ms':bg.audit[-1]['elapsed_ms'],'usage':captured.get('usage')},ensure_ascii=True),flush=True)
        # Do not spend foreground calls on a missing plan or count bare direct calls as guidance.
        if bg.audit[-1]['status']!='ready':continue
        for repeat in range(2):
            captured={};done=Event()
            cfg=replace(base,lean_decisions=True,compact_decisions=True,realtime_actions=True,realtime_reasoning=False,action_budget_seconds=7,hand_utilization_trial=False,review_counterattacks=False)
            policy=ModelPolicy(ChatProvider(cfg,transport(cfg,captured,done)),library,planning=False,reasoning=False)
            start=time.monotonic();row={'case_id':case['case_id'],'repeat':repeat}
            try:
                action,metadata=bg.choose(policy,case['snapshot'],case['actor'],case['legal_candidates'],[])
                row.update(candidate_id=action['candidate_id'],decision=metadata,source=metadata['source'])
            except Exception as error:row.update(source='error',error=str(error))
            row['elapsed_ms']=round((time.monotonic()-start)*1000)
            if not done.is_set():done.wait(58)
            if not done.is_set():raise RuntimeError('late_foreground_pending_stop')
            row['provider_observation']=deepcopy(captured);row['guidance_available']=bool(policy.route_guidance)
            row['valid_within_7s']=row['source']=='llm' and row['elapsed_ms']<=7000
            row['recommended']=row['source']=='llm' and row.get('candidate_id') in case['recommended']
            row['severe']=row['source']=='llm' and row.get('candidate_id') in case['severe']
            if policy.audit:row['model_packet']=policy.audit[-1].get('visible_request')
            report['rows'].append(row);save()
            print(json.dumps({k:row[k] for k in ('case_id','repeat','source','elapsed_ms','guidance_available','recommended','severe')},ensure_ascii=True),flush=True)
    report['summary']={'background_ready':sum(b['audit'][-1]['status']=='ready' for b in report['background']),
        'actual_api_attempts':len(report['background'])+len(report['rows']),
        'foreground_choices':len(report['rows']),'valid_within_7s':sum(r['valid_within_7s'] for r in report['rows']),
        'recommended':sum(r['recommended'] for r in report['rows']),'severe':sum(r['severe'] for r in report['rows'])}
    save();print(json.dumps(report['summary']),flush=True)

if __name__=='__main__':run_single_window()
