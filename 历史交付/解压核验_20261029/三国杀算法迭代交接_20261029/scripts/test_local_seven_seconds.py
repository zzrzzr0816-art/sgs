"""Local Qwen benchmark on fixed, previously recorded private observations."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from queue import Queue,Empty
import sys
from threading import Thread
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.model_policy import SYSTEM
from decision_engine.decision_packet import compact_decision_packet

def compact(packet):
    # Remove duplicate rule text and generic analysis, never remove legal actions
    # or the complete skills of the four public generals.
    return compact_decision_packet(packet)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--think',action='store_true')
    parser.add_argument('--warmup-only',action='store_true')
    args=parser.parse_args()
    endpoint='http://127.0.0.1:11435/api/chat';model='qwen3.5:4b'
    def call(messages,thinking,timeout=6.25):
        data={'model':model,'messages':messages,'stream':False,'think':thinking,
              'format':'json','keep_alive':'15m',
              'options':{'num_ctx':8192,'num_predict':512 if thinking else 200,'temperature':.2}}
        req=urllib.request.Request(endpoint,data=json.dumps(data,ensure_ascii=False).encode(),headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=timeout) as r:return json.load(r)
    before=time.monotonic()
    warm=call([{'role':'user','content':'只返回JSON：{"ready":true}'}],False,180)
    print(json.dumps({'warmup_seconds':round(time.monotonic()-before,3),'done_reason':warm.get('done_reason')},ensure_ascii=False),flush=True)
    if args.warmup_only:return
    prior=json.loads((ROOT/'logs/界甄姬界张角_对孙权张飞_20261006.json').read_text(encoding='utf-8'))
    selection=[('P1',0),('P2',5),('P3',1),('P4',0),('P4',4),('P1',7)]
    rows=[];path=ROOT/'logs'/('本地Qwen4B_七秒_'+('思考' if args.think else '直接决策')+'.json')
    for seat,index in selection:
        audit=prior['model_by_player'][seat]['audit'][index]
        packet=compact(audit['visible_request']);legal={a['candidate_id']:a for a in packet['legal_candidates']}
        messages=[{'role':'system','content':SYSTEM+'\n请将两个说明字符串各限制在40字以内，直接返回完整JSON。'},
                  {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}]
        queue=Queue(maxsize=1)
        def run():
            try:queue.put(('ok',call(messages,args.think)))
            except Exception as error:queue.put(('error',type(error).__name__))
        started=time.monotonic();Thread(target=run,daemon=True).start()
        try:status,body=queue.get(timeout=6.25)
        except Empty:status,body='timeout',None
        elapsed=time.monotonic()-started
        row={'seat':seat,'prior_audit_index':index,'candidate_count':len(legal),
             'elapsed_ms':round(elapsed*1000),'status':status,'request':packet,
             'baseline_decision':audit['decision'],'thinking_requested':args.think,'action_budget_ms':7000}
        if status=='ok':
            try:
                result=json.loads(body['message']['content'])
                valid=(set(result)=={'candidate_id','reason_short','team_intent'} and
                       all(isinstance(v,str) for v in result.values()) and result['candidate_id'] in legal and
                       bool(result['reason_short'].strip()) and len(result['reason_short'])<=250 and len(result['team_intent'])<=250)
                row.update(response=result,valid=valid,selected_action=legal.get(result.get('candidate_id')))
            except (ValueError,TypeError,KeyError):row.update(valid=False,error='invalid_output')
            row['metrics']={k:body.get(k) for k in ('done_reason','total_duration','load_duration','prompt_eval_count','prompt_eval_duration','eval_count','eval_duration')}
            row['thinking_observed']=bool(body.get('message',{}).get('thinking'))
        else:row.update(valid=False,error=body if status=='error' else 'deadline_exceeded')
        rows.append(row)
        path.write_text(json.dumps({'model':model,'warmup_excluded':True,'think':args.think,'cases':rows,
                                    'scope':'fixed recorded observations; no full match or win-rate claim'},ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in row.items() if k not in ('request','baseline_decision','selected_action','response')},ensure_ascii=False),flush=True)
        if status=='timeout':
            # Drain canceled/late work before the next case; outside action timing.
            try:queue.get(timeout=20)
            except Empty:raise RuntimeError('local_request_still_running')
    print(json.dumps({'cases':len(rows),'valid_within_deadline':sum(r['valid'] and r['elapsed_ms']<7000 for r in rows),'path':str(path)},ensure_ascii=False))

if __name__=='__main__':main()
