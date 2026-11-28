"""Repeat historical visible positions without exposing hidden simulation cards."""
import json
import argparse
import sys
from copy import deepcopy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.stdout.reconfigure(encoding='utf-8')
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,AIError
from decision_engine.rules import RuleLibrary

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',default='logs/推理重复验证')
    parser.add_argument('--repeats',type=int,default=2,choices=(1,2))
    args=parser.parse_args();destination=ROOT/args.output
    old=json.loads((ROOT/'logs/全玩家LLM_锦囊完整验证.json').read_text(encoding='utf-8'))
    provider=ChatProvider(AIConfig.from_env(max_calls=args.repeats*4))
    saved=destination.with_suffix('.json')
    previous=json.loads(saved.read_text(encoding='utf-8')) if saved.exists() else {}
    results=previous.get('results',[])
    provider.calls=previous.get('requests',0)
    provider.total_usage.update(previous.get('usage',{}))
    provider.failures=previous.get('failures',[])
    for repeat in range(1,args.repeats+1):
        for index,label in ((4,'自火攻支付'),(1,'顺手与制衡比较')):
            if any(r['repeat']==repeat and r['case']==label for r in results):continue
            source=old['model_audit'][index]['visible_request']
            visible=deepcopy(source['visible_state']);actor=visible['actor']
            state={**visible,'my_hand':visible['visible_hands'][actor],
                'teammate_hands':{p:h for p,h in visible['visible_hands'].items() if p!=actor}}
            policy=ModelPolicy(provider,RuleLibrary(ROOT/'generals'))
            policy.intent[actor]=source.get('previous_team_intent','')
            try:
                action,decision=policy.choose(state,actor,source['legal_candidates'],visible['public_history'])
                result={'repeat':repeat,'case':label,'action':action,'decision':decision}
            except AIError as error:
                result={'repeat':repeat,'case':label,'error':str(error)}
            results.append(result)
            output={'results':results,'requests':provider.calls,'usage':provider.total_usage,
                'failures':provider.failures,'limitation':'Repeated choices do not measure or prove maximum win rate.'}
            saved.parent.mkdir(parents=True,exist_ok=True)
            saved.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(result,ensure_ascii=False),flush=True)
    lines=['# 同局面推理验证','',f'每个局面测试{args.repeats}次；不向模型提供敌方手牌或牌堆顺序。','']
    for r in results:
        lines.append(f"- 第{r['repeat']}次，{r['case']}："+r.get('decision',{}).get('reason_short',r.get('error','')))
    lines+=['','这项验证不等于胜率评测，不能证明全局最优打法。']
    destination.with_suffix('.md').write_text('\n'.join(lines),encoding='utf-8')

if __name__=='__main__':main()
