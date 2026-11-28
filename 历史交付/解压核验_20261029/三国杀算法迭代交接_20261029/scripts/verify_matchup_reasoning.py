"""Live public-skill test: choose a wounded target whose dodge Liegong prohibits."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.stdout.reconfigure(encoding='utf-8')
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,AIError
from decision_engine.rules import RuleLibrary

s=initial_state(20261005);s['players']['P1']['general_id']='standard.huang_zhong'
s['hands']['P1']=[{'uid':'test-slash','name':'杀','suit':'heart','rank':10},
    {'uid':'own-dodge-1','name':'闪','suit':'heart','rank':2},{'uid':'own-dodge-2','name':'闪','suit':'diamond','rank':3}]
s['hands']['P2']=[{'uid':'hidden-'+str(i),'name':'闪','suit':'diamond','rank':4} for i in range(2)]
s['hands']['P3']=[{'uid':'other-hidden-'+str(i),'name':'闪','suit':'diamond','rank':5} for i in range(3)]
s['hands']['P4']=[];s['players']['P2']['hp']=1
sim=ResolutionSimulator(s);provider=ChatProvider(AIConfig.from_env(max_calls=2))
policy=ModelPolicy(provider,RuleLibrary(ROOT/'generals'))
output={'case':'黄忠3手牌，对方张飞1血2手牌、黄盖4血3手牌；敌方牌名未知。'}
try:
    action,decision=policy.choose(sim.state,'P1',sim.legal_actions('P1'),[])
    output.update(action=action,decision=decision,model_audit=policy.audit,
        chooses_liegong_lethal_target=action.get('effective_card_name')=='杀' and action.get('targets')==['P2'])
    sim.apply(action)
    output['response_candidates']=sim.legal_actions('P2') if sim.state['response_window'].get('actor')=='P2' else []
except AIError as e:output['error']=str(e)
output.update(usage=provider.total_usage,failures=provider.failures)
(ROOT/'logs/全角色技能推理验证.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in output.items() if k not in ('model_audit','decision')},ensure_ascii=False))
