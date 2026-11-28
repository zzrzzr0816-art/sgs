"""Live seven-second benchmark: fixed observations, no reasoning or retries."""
from dataclasses import replace
import json
from pathlib import Path
from queue import Queue,Empty
import sys
from threading import Thread
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.model_policy import AIConfig,ChatProvider,SYSTEM
from test_local_seven_seconds import compact

def main():
    config=replace(AIConfig.from_env(max_calls=1),model='deepseek-flash',timeout_seconds=6.25,max_output_tokens=350)
    prior=json.loads((ROOT/'logs/界甄姬界张角_对孙权张飞_20261006.json').read_text(encoding='utf-8'))
    selection=[('P1',0),('P2',5),('P3',1),('P4',0),('P4',4),('P1',7)]
    path=ROOT/'logs/DeepSeekFlash_非思考_七秒固定局面.json'
    rows=[]
    for seat,index in selection:
        audit=prior['model_by_player'][seat]['audit'][index]
        original=audit['visible_request'];packet=compact(original)
        legal={a['candidate_id']:a for a in packet['legal_candidates']}
        messages=[{'role':'system','content':SYSTEM+'\nreason_short和team_intent各不超过40字。返回完整JSON。'},
                  {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}]
        provider=ChatProvider(config);outcome=Queue(maxsize=1)
        def run(provider=provider,outcome=outcome,messages=messages):
            try:outcome.put(('ok',provider.complete(messages,reasoning=False)))
            except Exception as exc:outcome.put(('error',str(exc)))
        started=time.monotonic();Thread(target=run,daemon=True).start()
        try:status,result=outcome.get(timeout=6.25)
        except Empty:status,result='timeout',None
        elapsed=time.monotonic()-started
        valid=(status=='ok' and isinstance(result,dict) and set(result)=={'candidate_id','reason_short','team_intent'}
               and all(isinstance(v,str) for v in result.values()) and result['candidate_id'] in legal
               and bool(result['reason_short'].strip()) and len(result['reason_short'])<=250 and len(result['team_intent'])<=250)
        row={'seat':seat,'audit_index':index,'status':status,'valid':valid,'elapsed_ms':round(elapsed*1000),
             'response':result,'selected_action':legal[result['candidate_id']] if valid else None,
             'provider':provider.last_metadata.copy() if valid else {},'thinking_requested':False,
             'candidate_count':len(legal),'original_chars':len(json.dumps(original,ensure_ascii=False)),
             'compact_chars':len(json.dumps(packet,ensure_ascii=False)),'request':packet,
             'baseline_decision':audit['decision'], 'error':None if valid else result or 'deadline_exceeded'}
        rows.append(row)
        path.write_text(json.dumps({'model':'deepseek-flash','thinking':False,'action_budget_seconds':7,
              'model_wait_seconds':6.25,'cases':rows,'scope':'fixed prior observations, not a full match; baseline is not a gold answer'},ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in row.items() if k not in ('request','baseline_decision')},ensure_ascii=False),flush=True)
        if status=='timeout':
            try:outcome.get(timeout=20)
            except Empty:raise RuntimeError('late_request_still_running')
    print(json.dumps({'cases':len(rows),'valid_within_7s':sum(r['valid'] and r['elapsed_ms']<7000 for r in rows),'path':str(path)},ensure_ascii=False))

if __name__=='__main__':main()
