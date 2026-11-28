"""Closed-loop demonstration exclusively through observe/legal_actions/step.

The example chooser is outside the rule world. It does not train a policy.
"""
import json
import sys
import argparse
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model import GameWorld
from decision_engine.play_policy import choose_action


def pick(obs,actions):
    # Demonstrate choices using only the projected observation and action descriptors.
    return choose_action(obs, actions)[0]


def main():
    parser=argparse.ArgumentParser(description='纯算法对局；默认严格最大收益搜索，不调用模型')
    parser.add_argument('--policy',choices=['maximum','heuristic','realtime'],default='maximum')
    parser.add_argument('--extra-actions',type=int,default=None)
    parser.add_argument('--nodes',type=int,default=20000)
    parser.add_argument('--samples',type=int,default=3)
    parser.add_argument('--decision-seconds',type=float,default=5)
    parser.add_argument('--max-steps',type=int,default=2000)
    parser.add_argument('--output',type=Path,help='另存本次完整对局日志JSON')
    args=parser.parse_args()
    from decision_engine.offline_guard import no_network
    with no_network() as network:
        run(network,args)


def run(network,args):
    from decision_engine.maximum_gain_search import MaximumGainSearch,SearchIncomplete
    w=GameWorld(['标/虎/张飞','标/虎/赵云','标/主/孙权','标/主/刘备'],seed=17)
    search=MaximumGainSearch(extra_actions=args.extra_actions,samples=args.samples,
                             max_nodes=args.nodes,max_seconds=args.decision_seconds)
    from decision_engine.realtime_search import RealtimeSearch
    realtime=RealtimeSearch(decision_ms=args.decision_seconds*1000,max_nodes=args.nodes)
    records=[];status='STEP_LIMIT';stopped_decision=None
    for number in range(args.max_steps):
        if w.match_state['ended']: break
        for player in w.players:
            actions=w.legal_actions(player)
            if not actions: continue
            observation=w.observe(player)
            if len(actions)==1:
                selected=actions[0];value_packet={'source':'ONLY_LEGAL_ACTION','model_api_calls':0}
            elif args.policy=='maximum':
                try:selected,value_packet=search.choose(w,player)
                except SearchIncomplete as error:
                    stopped_decision=error.report;status='SEARCH_INCOMPLETE';break
            elif args.policy=='realtime':selected,value_packet=realtime.choose(w,player)
            else:selected,value_packet=choose_action(observation,actions)
            result=w.step(selected)
            records.append({'number':number+1,'actor':player,'action':selected,'result':result,'play_value':value_packet})
            break
        else: raise RuntimeError('Nonterminal state has no legal action')
        if stopped_decision is not None:break
        if len(records)%50==0: print('steps',len(records),'turns',w.turn_state['number'],flush=True)
    if w.match_state['ended']:status='COMPLETED'
    assert w.digest()==w.replay().digest()
    output=ROOT/'模拟日志'; output.mkdir(exist_ok=True)
    report={'interface':'observe -> legal_actions -> external chooser -> step','seed':17,
            'templates':w.initial_templates,'mode_profile':w.PROFILE,'template_versions':w.template_versions,
            'driver':args.policy,'status':status,'stopped_decision':stopped_decision,
            'provenance':'real_runtime','training_eligible':False,
            'network':network,'model_api_calls':0,
            'match':w.match_state,'turns':w.turn_state['number'],
            'steps':len(records),'replay_equal':True,'final_digest':w.digest(),'records':records}
    name={'maximum':'纯算法最大收益闭环对局_20261015.json','heuristic':'启发式对照对局_20261015.json',
          'realtime':'实时算法闭环对局_20261015.json'}[args.policy]
    log_path=args.output or output/name
    log_path.parent.mkdir(parents=True,exist_ok=True)
    log_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:report[k] for k in ('status','turns','steps','match','replay_equal')}))


if __name__=='__main__': main()
