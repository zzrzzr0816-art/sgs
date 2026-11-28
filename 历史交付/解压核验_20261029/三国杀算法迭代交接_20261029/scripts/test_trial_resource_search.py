"""Rule-verifiable decision probes, not a match win-rate or training dataset."""
import copy
import json
from pathlib import Path
import statistics
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.benchmark_world_models import fixtures,verify,base,give,hp,pick,settle
from decision_engine.trial_resource_search import TrialResourceSearch


def main():
    results=[]
    rows=fixtures()
    w=base();hp(w,'P3',0);hp(w,'P2',2)
    wine=give(w,'酒');slash=give(w,'杀')
    rows.append(('wine_then_slash',w,'P1',pick(w,'P1','USE_CARD',uid=wine),'win',slash))
    for row in rows:
        name,w,actor,gold,criterion,followup=row
        action,report=TrialResourceSearch().choose(w,actor)
        try:correct=verify(row,action)
        except (StopIteration,RuntimeError):correct=False
        results.append({'case':name,'criterion':criterion,'correct':correct,
                        'oracle_action':gold,'chosen_action':action,'report':report})
        print(name,correct,report['elapsed_ms'],flush=True)
    # Independent self/ally/enemy rescue cases; score must not blindly save enemies.
    for target in ['P1','P4','P2']:
        w=base();hp(w,target,1);give(w,'桃');w.command('damage',source='P3',target=target)
        actor='P1';action,report=TrialResourceSearch(extra_actions=0).choose(w,actor)
        expected='RESCUE' if target in ('P1','P4') else 'PASS'
        child=copy.deepcopy(w);child.step(action)
        results.append({'case':'rescue_'+target,'criterion':expected,'correct':action['type']==expected,
                        'chosen_action':action,'report':report})
        print('rescue_'+target,action['type']==expected,report['elapsed_ms'],flush=True)
    w=base();give(w,'酒')
    a,r=TrialResourceSearch().choose(w,'P1')
    results.append({'case':'wine_without_slash','criterion':'END_PLAY_PHASE','correct':a['type']=='END_PLAY_PHASE',
                    'chosen_action':a,'report':r})
    print('wine_without_slash',a['type']=='END_PLAY_PHASE',r['elapsed_ms'],flush=True)
    # Input privacy: swapping hidden enemy cards cannot alter sampled evaluations.
    w=base();give(w,'杀');give(w,'闪','P2');give(w,'桃','P3')
    swapped=copy.deepcopy(w)
    k2=('HAND','P2',None);k3=('HAND','P3',None)
    swapped.zones[k2],swapped.zones[k3]=swapped.zones[k3],swapped.zones[k2]
    a,r=TrialResourceSearch(extra_actions=0).choose(w,'P1')
    b,s=TrialResourceSearch(extra_actions=0).choose(swapped,'P1')
    privacy=(a==b and [x['score'] for x in r['rankings']]==[x['score'] for x in s['rankings']])
    out=ROOT/'模拟日志/临时纯算法_一血两牌_20261008';out.mkdir(parents=True,exist_ok=True)
    times=[r['report']['elapsed_ms'] for r in results]
    summary={'cases':len(results),'correct':sum(x['correct'] for x in results),
             'accuracy':sum(x['correct'] for x in results)/len(results),
             'median_ms':statistics.median(times),'max_ms':max(times),
             'truncated_candidates':sum(x['report']['truncated_candidates'] for x in results),
             'hidden_permutation_invariant':privacy,'model_calls':0,
             'scope':'Authored rule-verifiable fixtures only; no match win rate or general strategy accuracy'}
    (out/'测试结果.json').write_text(json.dumps({'summary':summary,'results':results},ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
