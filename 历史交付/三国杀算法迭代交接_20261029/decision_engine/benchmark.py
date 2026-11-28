"""Fixed-snapshot benchmark. Caller supplies a policy; this module never opens an API."""
from collections import Counter
from copy import deepcopy
import math
import time


def run_benchmark(case,policy_factory,repeats=20):
    recommended=set(case['recommended']);acceptable=set(case['acceptable']);severe=set(case['severe'])
    legal={a['candidate_id'] for a in case['legal_candidates']}
    if not (recommended|acceptable|severe)<=legal or (recommended|acceptable)&severe:
        raise ValueError('invalid_benchmark_labels')
    if repeats<1:raise ValueError('invalid_repeats')
    rows=[]
    for _ in range(repeats):
        policy=policy_factory();started=time.monotonic()
        try:
            action,meta=policy.choose(deepcopy(case['snapshot']),case['actor'],deepcopy(case['legal_candidates']),deepcopy(case.get('public_history',[])))
            row={'candidate_id':action['candidate_id'],'source':meta['source'],'decision':deepcopy(meta)}
        except Exception as error:row={'candidate_id':None,'error':str(error)}
        row['elapsed_ms']=(time.monotonic()-started)*1000;rows.append(row)
    counts=Counter(r['candidate_id'] for r in rows if r.get('source')=='llm')
    durations=sorted(r['elapsed_ms'] for r in rows)
    return {'case_id':case['case_id'],'runs':rows,'metrics':{
        'severe_error_rate':sum(r['candidate_id'] in severe for r in rows)/repeats,
        'recommended_rate':sum(r.get('source')=='llm' and r['candidate_id'] in recommended for r in rows)/repeats,
        'acceptable_rate':sum(r.get('source')=='llm' and r['candidate_id'] in recommended|acceptable for r in rows)/repeats,
        'decision_consistency':max(counts.values(),default=0)/repeats,
        'failure_or_fallback_rate':sum(r.get('source')!='llm' for r in rows)/repeats,
        'p50_ms':durations[math.ceil(.5*repeats)-1],'p95_ms':durations[math.ceil(.95*repeats)-1]}}
