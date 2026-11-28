"""Live model test of an immediate win visible from public facts."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,AIError
from decision_engine.rules import RuleLibrary
from decision_engine.reward import public_snapshot,settled_reward

state=initial_state(20261005)
state['players']['P1']['general_id']='standard.zhang_fei'
state['players']['P2']['hp']=2
state['players']['P3']['alive']=False
state['players']['P3']['hp']=0
state['hands']={p:[] for p in state['players']}
state['hands']['P1']=[{'uid':'test-wine','name':'酒','suit':'spade','rank':9},
                    {'uid':'test-slash','name':'杀','suit':'heart','rank':10}]
sim=ResolutionSimulator(state)
before_reward=public_snapshot(sim.state)
provider=ChatProvider(AIConfig.from_env(max_calls=6))
policy=ModelPolicy(provider,RuleLibrary(ROOT/'generals'))
results=[]
error=None
try:
    for step in range(8):
        window=sim.state.get('response_window',{})
        actor=window['actor'] if window.get('active') else 'P1'
        candidates=sim.legal_actions(actor)
        if not candidates:break
        action,decision=policy.choose(sim.state,actor,candidates,[])
        results.append({'action':action,'decision':decision})
        sim.apply(action)
        if not sim.state['players']['P2']['alive']:break
except AIError as e:error=str(e)
output={'scenario':'Only enemy P2 alive, 2 HP, zero hand cards, no armor; own wine and slash. All relevant enemy facts public.',
    'settled_reward':settled_reward(before_reward,public_snapshot(sim.state),['P1','P4'],sim.events),
    'decisions':results,'model_audit':policy.audit,'enemy_defeated':not sim.state['players']['P2']['alive'],
    'error':error,'usage':provider.total_usage,'failures':provider.failures,
    'limitation':'A visible immediate-win case does not establish general maximum win rate.'}
(ROOT/'logs/确定击杀推理验证.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'enemy_defeated':output['enemy_defeated'],'error':error,'actions':[r['action'] for r in results]},ensure_ascii=False))
