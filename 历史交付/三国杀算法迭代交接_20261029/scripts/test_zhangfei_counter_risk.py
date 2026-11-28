"""Re-evaluate the exact Zhang Fei observations, without replaying favorable draws."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import sys
import argparse
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.rules import RuleLibrary

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--initial-only',action='store_true');args=parser.parse_args()
    original=ROOT/'logs/界甄姬界张角_对孙权张飞_20261012_7秒行动.json'
    prior=json.loads(original.read_text(encoding='utf-8'))
    config=replace(AIConfig.from_env(max_calls=6),review_counterattacks=args.initial_only)
    policy=ModelPolicy(ChatProvider(config),RuleLibrary(ROOT/'generals'),planning=False,reasoning=False)
    rows=[];path=ROOT/'logs/张飞对张角_反击风险修订复测.json'
    if args.initial_only:path=path.with_name('张飞对张角_动作一致性复核复测.json')
    for i in ((0,) if args.initial_only else (0,1,2)):
        old=prior['model_by_player']['P3']['audit'][i]
        packet=old['visible_request'];visible=packet['visible_state']
        state=deepcopy(visible)
        state['hands']={s:deepcopy(visible['visible_hands'].get(s,[])) for s in state['players']}
        state['deck']=[];state['discard']=[]
        policy.intent=deepcopy(packet.get('teammate_intents',{}))
        action,decision=policy.choose(state,'P3',packet['legal_candidates'],visible.get('public_history',[]))
        row={'case_index':i,'before':old['decision'],'after':decision,'action':action,
             'attack_jiao':action.get('targets')==['P4'] and action.get('effective_card_name') in {'杀','火杀','雷杀'},
             'audit':deepcopy(policy.audit[-1])}
        rows.append(row)
        path.write_text(json.dumps({'cases':rows,'scope':'three exact prior observations; independent choices, not a new match'},ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in row.items() if k!='audit'},ensure_ascii=False),flush=True)
    print(json.dumps({'cases':len(rows),'still_attack_jiao':sum(r['attack_jiao'] for r in rows),'deadline_fallbacks':sum(r['after']['source']=='deadline_fallback' for r in rows)},ensure_ascii=False))

if __name__=='__main__':main()
