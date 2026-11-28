"""12-call controlled pilot: focused input, none/low/high with late usage captured."""
from pathlib import Path
from dataclasses import replace
from copy import deepcopy
from threading import Event
from urllib import request
import json,sys,time,math
import requests
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,NoRedirect
from decision_engine.rules import RuleLibrary
OUT=ROOT/'logs/reasoning_budget_pilot_20261006_requests';OUT.mkdir(exist_ok=True)
if (OUT/'report.json').exists():raise RuntimeError('pilot_report_exists_use_a_new_directory')
config=AIConfig.from_env(max_calls=1);library=RuleLibrary(ROOT/'generals')
cases=[json.loads((ROOT/p).read_text(encoding='utf-8')) for p in ('fixtures/decision_benchmark.json','fixtures/hand_utilization_dying_case.json')]
report={'model':config.model,'calls_limit':12,'repeats':2,'rows':[],'configurations':{'none':{'thinking':False,'realtime':True,'output_cap':350},'low':{'thinking':True,'effort':'low','realtime':True,'total_generation_cap':1536},'high_reference':{'thinking':True,'effort':'high','realtime':False,'total_generation_cap':4096,'timeout_seconds':35}},'input_mode':'lossless candidate table, original skills, visible state; no scalar hand scores; no background planning yet','transport':'requests with TLS verification and configured proxy; redirects disabled','price_scope':'USD off-peak/peak published rates, estimate only; no actual billing reconciliation'}

def save():
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')

for repetition in range(2):
 for case in cases:
  for mode in ('none','low','high_reference'):
   captured={};done=Event()
   cfg=replace(config,lean_decisions=True,compact_decisions=True,hand_utilization_trial=False,review_counterattacks=False,realtime_actions=mode!='high_reference',realtime_reasoning=mode=='low',reasoning_effort='high' if mode=='high_reference' else 'low',reasoning_max_tokens=4096,reasoning_timeout_seconds=35,timeout_seconds=35,action_budget_seconds=7)
   def complete(payload,cfg=cfg,captured=captured,done=done):
    started=time.monotonic();captured['request']={'max_tokens':payload['max_tokens'],'thinking':payload.get('thinking'),'reasoning_effort':payload.get('reasoning_effort'),'input_chars':sum(len(m['content']) for m in payload['messages'])}
    try:
     response=requests.post(cfg.base_url.rstrip('/')+'/chat/completions',json=payload,headers={'Authorization':'Bearer '+cfg.api_key},timeout=(10,35),allow_redirects=False)
     if 300<=response.status_code<400:raise RuntimeError('provider_redirect_rejected')
     response.raise_for_status();body=response.json()
     captured['usage']=deepcopy(body.get('usage',{}));choice=body['choices'][0];captured['finish_reason']=choice.get('finish_reason');captured['returned_model']=body.get('model');captured['reasoning_observed']=bool(choice['message'].get('reasoning_content'))
     try:captured['returned_decision']=json.loads(choice['message']['content'])
     except (ValueError,TypeError):captured['returned_decision']=None
     return body
    except Exception as e:
     captured['transport_error']=type(e).__name__;raise
    finally:captured['response_elapsed_ms']=round((time.monotonic()-started)*1000);done.set()
   policy=ModelPolicy(ChatProvider(cfg,complete),library,planning=False,reasoning=mode=='high_reference')
   started=time.monotonic();row={'case_id':case['case_id'],'mode':mode,'repetition':repetition,'candidate_id':None}
   try:
    action,metadata=policy.choose(deepcopy(case['snapshot']),case['actor'],deepcopy(case['legal_candidates']),deepcopy(case.get('public_history',[])))
    row.update(candidate_id=action['candidate_id'],decision=metadata,source=metadata['source'])
   except Exception as e:row.update(source='error',error=str(e))
   row['decision_elapsed_ms']=round((time.monotonic()-started)*1000)
   if not done.is_set():done.wait(46)
   if not done.is_set():raise RuntimeError('stop_before_overlapping_late_request')
   row['provider_observation']=deepcopy(captured)
   row['valid_within_7s']=row['source']=='llm' and row['decision_elapsed_ms']<=7000
   row['severe_executed_choice']=row['source']=='llm' and row['candidate_id'] in case['severe']
   returned=captured.get('returned_decision');row['returned_severe_label']=isinstance(returned,dict) and returned.get('candidate_id') in case['severe']
   row['provider_failures']=deepcopy(policy.provider.failures)
   if policy.audit and 'visible_request' in policy.audit[-1]:row['model_packet']=policy.audit[-1]['visible_request']
   usage=captured.get('usage',{});hit=usage.get('prompt_cache_hit_tokens');miss=usage.get('prompt_cache_miss_tokens');output=usage.get('completion_tokens')
   if all(type(x) is int for x in (hit,miss,output)):
    row['estimated_usd']={'off_peak':(hit*.003+miss*.15+output*.6)/1_000_000,'peak':(hit*.006+miss*.3+output*1.2)/1_000_000}
   report['rows'].append(row);save()
   print(json.dumps({k:v for k,v in row.items() if k not in ('model_packet','provider_failures','provider_observation','decision')},ensure_ascii=True),flush=True)

report['summary']={}
for mode in report['configurations']:
 rows=[r for r in report['rows'] if r['mode']==mode];dur=sorted(r['decision_elapsed_ms'] for r in rows)
 report['summary'][mode]={'calls':len(rows),'valid_within_7s':sum(r['valid_within_7s'] for r in rows),'valid_returned_choices':sum(r['source']=='llm' for r in rows),'severe_valid_choices':sum(r['severe_executed_choice'] for r in rows),'p50_ms':dur[math.ceil(.5*len(dur))-1],'p95_ms':dur[math.ceil(.95*len(dur))-1],'returned_severe_labels':sum(r['returned_severe_label'] for r in rows),'known_cost_usd':{period:sum(r.get('estimated_usd',{}).get(period,0) for r in rows) for period in ('off_peak','peak')},'cost_unknown_calls':sum('estimated_usd' not in r for r in rows)}
save();print(json.dumps(report['summary'],ensure_ascii=True),flush=True)
