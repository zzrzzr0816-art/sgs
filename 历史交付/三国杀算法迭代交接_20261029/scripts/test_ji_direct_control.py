"""Two-call direct control, identical final foreground rules and snapshot."""
from test_ji_background_pilot import *

def run_control():
    out=ROOT/'logs/ji_direct_control_20261006';out.mkdir(exist_ok=True)
    if (out/'report.json').exists():raise RuntimeError('report_exists_no_repeat_spending')
    cfg=replace(AIConfig.from_env(max_calls=1),lean_decisions=True,compact_decisions=True,realtime_actions=True,realtime_reasoning=False,action_budget_seconds=7)
    library=RuleLibrary(ROOT/'generals');case=next(c for c in cases() if c['case_id']=='defend_keep_only_dodge');report={'case_id':case['case_id'],'rows':[]}
    for repeat in range(2):
        captured={};done=Event();policy=ModelPolicy(ChatProvider(cfg,transport(cfg,captured,done)),library,planning=False,reasoning=False)
        start=time.monotonic();row={'repeat':repeat}
        try:
            action,metadata=policy.choose(case['snapshot'],'P1',case['legal_candidates'],[])
            row.update(candidate_id=action['candidate_id'],decision=metadata,source=metadata['source'])
        except Exception as error:row.update(source='error',error=str(error))
        row['elapsed_ms']=round((time.monotonic()-start)*1000)
        if not done.is_set():done.wait(58)
        if not done.is_set():raise RuntimeError('late_request_pending')
        row['provider_observation']=deepcopy(captured);row['recommended']=row['source']=='llm' and row.get('candidate_id') in case['recommended']
        row['severe']=row['source']=='llm' and row.get('candidate_id') in case['severe']
        if policy.audit:row['model_packet']=policy.audit[-1].get('visible_request')
        report['rows'].append(row);(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in row.items() if k not in ('model_packet','provider_observation','decision')}),flush=True)

if __name__=='__main__':run_control()
