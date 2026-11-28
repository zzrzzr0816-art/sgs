"""12-call interleaved input comparison; no planning/review calls or retries."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.test_ji_background_pilot import *

def mixed_cases():
    s=initial_state(20261006);s['hands']={p:[] for p in s['players']}
    for pid,gid in zip(s['players'],('ji.张春华','standard.zhang_fei','boundary.界甄姬','boundary.界张角')):
        s['players'][pid].update(general_id=gid,skill_state='user_text_enabled')
    s['players']['P1'].update(hp=1,max_hp=4,ji_qingjue_used=True)
    s['players']['P2']['hp']=1;s['current_player']='P2'
    s['hands']['P1']=[card('only_flash','闪')];s['hands']['P2']=[card('declared_sha','杀')]
    s['deck']=[card('future_'+str(i),'杀') for i in range(20)]
    sim=ResolutionSimulator(s)
    attack=next(a for a in sim.legal_actions('P2') if a.get('effective_card_name')=='杀' and a['targets']==['P1']);sim.apply(attack)
    out=[]
    for name,recommend_type,severe_type in (('qingshi_offer','decline_skill','activate_skill'),('dodge_response','use_card','decline_response')):
        actions=sim.legal_actions('P1')
        out.append({'case_id':name,'actor':'P1','snapshot':deepcopy(sim.state),'legal_candidates':deepcopy(actions),
            'recommended':[a['candidate_id'] for a in actions if a['type']==recommend_type],
            'severe':[a['candidate_id'] for a in actions if a['type']==severe_type],
            'fixture_scope':'Explicit test HP/attributes and empty other hands; source has already used Sha. Qingjue used. No automatic rescue from others current skills.'})
        if name=='qingshi_offer':sim.apply(next(a for a in actions if a['type']=='decline_skill'))
    return out

def run_lineup_test():
    out=ROOT/'logs/lineup_knowledge_latency_20261006';out.mkdir(exist_ok=True)
    if (out/'report.json').exists():raise RuntimeError('report_exists_no_repeat_spending')
    base=AIConfig.from_env(max_calls=1);library=RuleLibrary(ROOT/'generals');fixtures=mixed_cases()
    report={'model':base.model,'max_calls':12,'rows':[],'fixtures':fixtures,
      'scope':'Two windows of a four-general lineup, two repetitions, three input modes. Original exact skills/current state/legal candidates/card rules preserved in every mode. No thinking, background planning, branches or retries. Current raw baseline already contains only the four in-play generals, not 351 generals.',
      'modes':{'raw':'Current four raw skill dossiers, no added strategy knowledge','lineup':'Four role-specific knowledge packs with all strategic notes','window':'Same four role-specific packs, strategy notes filtered to current window'},
      'latency_scope':'Foreground decision including input preparation; provider time recorded separately. Warm-cache and network variance retained; four samples per mode cannot establish reliable P95.'}
    def save():(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    save()
    for repeat in range(2):
        for case in fixtures:
            order=('raw','lineup','window') if repeat==0 else ('window','raw','lineup')
            for mode in order:
                captured={};done=Event()
                cfg=replace(base,lean_decisions=True,compact_decisions=True,knowledge_augmented=mode!='raw',knowledge_scope='lineup' if mode=='lineup' else 'window',
                    realtime_actions=True,realtime_reasoning=False,review_counterattacks=False,hand_utilization_trial=False,action_budget_seconds=7)
                policy=ModelPolicy(ChatProvider(cfg,transport(cfg,captured,done)),library,planning=False,reasoning=False)
                start=time.monotonic();row={'case_id':case['case_id'],'repeat':repeat,'mode':mode}
                try:
                    action,metadata=policy.choose(case['snapshot'],'P1',case['legal_candidates'],[])
                    row.update(source=metadata['source'],candidate_id=action['candidate_id'],decision=metadata)
                except Exception as error:row.update(source='error',error=str(error))
                row['elapsed_ms']=round((time.monotonic()-start)*1000)
                if not done.is_set():done.wait(58)
                if not done.is_set():raise RuntimeError('pending_request_stop')
                row['provider_observation']=deepcopy(captured)
                row['valid_7s']=row['source']=='llm' and row['elapsed_ms']<=7000
                row['recommended']=row['source']=='llm' and row.get('candidate_id') in case['recommended']
                row['severe']=row['source']=='llm' and row.get('candidate_id') in case['severe']
                if policy.audit:row['model_packet']=policy.audit[-1].get('visible_request')
                report['rows'].append(row);save()
                print(json.dumps({k:row[k] for k in ('case_id','repeat','mode','source','elapsed_ms','recommended','severe')},ensure_ascii=True),flush=True)
    summary={}
    for mode in report['modes']:
        rows=[r for r in report['rows'] if r['mode']==mode];dur=sorted(r['elapsed_ms'] for r in rows);usages=[r['provider_observation'].get('usage') for r in rows]
        summary[mode]={'samples':len(rows),'valid_7s':sum(r['valid_7s'] for r in rows),'recommended':sum(r['recommended'] for r in rows),'severe':sum(r['severe'] for r in rows),
            'p50_ms':(dur[1]+dur[2])/2,'max_ms':max(dur),'mean_prompt_tokens':sum((u or {}).get('prompt_tokens',0) for u in usages)/len(rows),
            'mean_generation_tokens':sum((u or {}).get('completion_tokens',0) for u in usages)/len(rows),
            'cache_hit_tokens':sum((u or {}).get('prompt_cache_hit_tokens',0) for u in usages),'usage_unknown':sum(u is None for u in usages)}
    report['summary']=summary;save();print(json.dumps(summary),flush=True)

if __name__=='__main__':run_lineup_test()
