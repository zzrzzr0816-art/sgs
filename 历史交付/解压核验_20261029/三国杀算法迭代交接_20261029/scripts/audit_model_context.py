"""Local model integrity audit and frozen-input byte comparison. No API calls."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import ast
import json
from copy import deepcopy
from collections import Counter
from world_model.card_models import ROOT,build_models,registry
from world_model.runtime_compiler import load_character,compile_character
from world_model.skill_branches import validate_branches
from world_model.timing import EVENTS,WINDOWS,QUERIES,ALIASES,ACTIVATION_TYPES,canonical_timing
from world_model.action_context import action_facts
from decision_engine.world_agent import packet
from decision_engine.context_projection import expand_rule_facts

def size(v):return len(json.dumps(v,ensure_ascii=False,separators=(',',':')).encode('utf-8'))

def baseline(obs,actions,defs):
    obs=deepcopy(obs);obs['public_history']=obs.get('public_history',[])[-30:]
    return {'observation':obs,'card_rules':[{'name':d['display_name'],'rule':d['rule_text'],'contract':registry()[d['display_name']]} for d in defs],
            'legal_candidates':[{'candidate_id':f'A{i:03d}','type':a['type'],'operation':a['operation'],
                                 'parameters':a['parameters'],'rule_facts':action_facts(obs,a)} for i,a in enumerate(actions)]}

def main():
    catalog=json.loads((ROOT/'cards/golden_2v2.json').read_text(encoding='utf-8'))
    models=build_models(catalog)
    assert models==json.loads((ROOT/'模型/卡牌/运行时卡牌模型.json').read_text(encoding='utf-8'))
    index=json.loads((ROOT/'模型/运行角色索引.json').read_text(encoding='utf-8'))
    templates=[load_character(ROOT/'模型',row['template_id']) for row in index['characters']]
    templates.append(compile_character(json.loads((ROOT/'模型/万象/兑/司马师.json').read_text(encoding='utf-8')),review=False))
    skills=branches=0
    for t in templates:
        for s in t['skills']:
            if s['status']!='EXECUTABLE':continue
            skills+=1;branches+=len(validate_branches(s))
    literal_nodes=set()
    for path in (ROOT/'world_model').glob('*.py'):
        tree=ast.parse(path.read_text(encoding='utf-8'))
        for call in ast.walk(tree):
            if isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and call.func.attr=='_stage' and len(call.args)>1:
                node=call.args[1]
                if isinstance(node,ast.Constant) and isinstance(node.value,str):literal_nodes.add(canonical_timing(node.value))
    timing_path=ROOT/'模型/世界/时机注册表.json'
    before=json.loads(timing_path.read_text(encoding='utf-8'))
    missing=sorted(EVENTS-set(before['events']))
    before.update(events=sorted(EVENTS),windows=sorted(WINDOWS),queries=sorted(QUERIES),aliases=ALIASES,activation_types=sorted(ACTIVATION_TYPES))
    timing_path.write_text(json.dumps(before,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    log=json.loads((ROOT/'模拟日志/角色分支优化后_真实不思考对局_20261008/fast.json').read_text(encoding='utf-8'))
    rows=[]
    for step in log['steps']:
        if step.get('driver')!='MODEL' or not step.get('legal_actions'):continue
        obs=step['observation'];actions=step['legal_actions'];new=packet(obs,actions)
        for a,c in zip(actions,new['legal_candidates']):assert expand_rule_facts(new,c)==action_facts(obs,a)
        old_bytes=size(baseline(obs,actions,catalog['cards']));new_bytes=size(new)
        rows.append({'step':step['number'],'candidates':len(actions),'before_utf8_bytes':old_bytes,'after_utf8_bytes':new_bytes,
                     'reduction_percent':round(100*(1-new_bytes/old_bytes),2)})
    total_before=sum(r['before_utf8_bytes'] for r in rows);total_after=sum(r['after_utf8_bytes'] for r in rows)
    result={'scope':'27 fully executable characters plus Sima Shi Baiyi; uncompiled skills remain uncompiled',
            'physical_cards':len(models['physical_instances']),'card_names':len(models['rules']),
            'virtual_templates':len(models['virtual_templates']),'full_characters':len(index['characters']),
            'partial_characters':1,'executable_skills':skills,'branches':branches,
            'registered_nodes':len(EVENTS|WINDOWS|QUERIES),'verified_literal_emission_nodes':len(literal_nodes),
            'synchronized_registry_nodes':missing,
            'virtual_execution_limits':dict(Counter(v['execution_support'] for v in models['virtual_templates'])),
            'context_comparison':{'source':'frozen observations/actions from previous real match; current contracts for both sides',
                                  'requests':len(rows),'before_utf8_bytes':total_before,'after_utf8_bytes':total_after,
                                  'reduction_percent':round(100*(1-total_after/total_before),2),'unit':'UTF8_BYTES_NOT_BILLED_TOKENS',
                                  'all_candidates_and_facts_roundtrip':True,'rows':rows},
            'paid_model_calls':0,'strategy_accuracy_verified':False,'client_verified':False}
    path=ROOT/'模型/建模筛查与上下文精简验收.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='context_comparison'},ensure_ascii=False))
    print(json.dumps({k:v for k,v in result['context_comparison'].items() if k!='rows'},ensure_ascii=False))

if __name__=='__main__':main()
