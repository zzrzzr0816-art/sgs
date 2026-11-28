"""Live LLM mark/order probe; preserves the 160 physical golden-deck cards."""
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
from decision_engine.liucheng_resolution import GID

s=initial_state(20261005)
pool=s['deck']+[c for h in s['hands'].values() for c in h]
def take(name):
    c=next(c for c in pool if c['name']==name);pool.remove(c);return c
s['hands']={p:[] for p in s['players']}
s['hands']['P1']=[take('杀'),take('铁索连环')]
s['players']['P1'].update(general_id=GID,gender='female',marks={'椎':1},equipment=[take('青釭剑')])
s['players']['P2'].update(hp=2,equipment=[take('绝影')])
s['players']['P3'].update(alive=False,hp=0)
s['players']['P4']['judgment']=[take('乐不思蜀')]
s['deck']=sorted(pool,key=lambda c:c['name']!='闪')
s['phase_id']='liucheng-midgame-probe';s['my_hand']=[];s['alcohol_used']=0
sim=ResolutionSimulator(s)
provider=ChatProvider(AIConfig.from_env(max_calls=12))
policy=ModelPolicy(provider,RuleLibrary(ROOT/'generals'))
start=public_snapshot(sim.state);results=[];error=None
intro='残局测试：P1谋刘赪已有1枚椎，杀与铁索，青釭剑；敌P2两血空手带绝影，P3已阵亡；队友P4中乐。初始椎来自此前对局。体力上限4为测试参数。牌堆不向模型公开。'
def save():
    output={'scenario':intro,'decisions':results,'events':sim.events,'model_audit':policy.audit,
            'enemy_defeated':not sim.state['players']['P2']['alive'],'error':error,
            'usage':provider.total_usage,'failures':provider.failures,
            'settled_reward':settled_reward(start,public_snapshot(sim.state),['P1','P4'],sim.events),
            'limitation':'单一可见残局不证明全局最优胜率；非完整随机对局。'}
    (ROOT/'logs/谋刘赪复杂技能实测.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# 谋刘赪：真实LLM复杂技能测试','',intro,'','全部选择经模型代理；唯一合法动作由规则自动执行。','']
    for i,r in enumerate(results,1):
        a=r['action'];d=r['decision']
        lines += [f"{i}. {a['actor']}：{a.get('effective_card_name',a['type'])} → {','.join(a.get('targets',[])) or '无目标'}。椎：{r['marks_before']} → {r['marks_after']}。",
                  f"   决策摘要：{d.get('reason_short',str(d))}"]
        for e in r['events']:
            if e['timing_id'] in {'mark_changed','damage_applied','skill_triggered','cards_drawn','player_died','game_over'}:
                lines.append('   结算：'+json.dumps(e,ensure_ascii=False))
    lines += ['',f"结果：{'击杀最后一名敌人，团队获胜' if output['enemy_defeated'] else '未完成击杀'}；API错误：{error or '无'}。",
              f"实际API调用：{provider.calls}；用量：{json.dumps(provider.total_usage)}。",'',output['limitation']]
    (ROOT/'logs/谋刘赪复杂技能实测.md').write_text('\n'.join(lines),encoding='utf-8')
try:
    for step in range(24):
        if not sim.state['players']['P2']['alive']:break
        w=sim.state['response_window'];actor=w['actor'] if w.get('active') else 'P1'
        candidates=sim.legal_actions(actor)
        if not candidates:break
        print(json.dumps({'step':step+1,'actor':actor,'choices':len(candidates)},ensure_ascii=True),flush=True)
        before=public_snapshot(sim.state);mark=sim.state['players']['P1']['marks']['椎'];cursor=len(sim.events)
        # Raw engine events contain private draw UIDs and queued internal frames.
        history=[{k:e[k] for k in ('timing_id','actor','target','card_name','mark','before','after','reason','amount') if k in e}
                 for e in sim.events if e['timing_id'] in {'card_using','mark_changed','damage_applied','player_died','use_finished'}]
        action,decision=policy.choose(sim.state,actor,candidates,history[-20:])
        sim.apply(action)
        policy.record_settled_transition(before,public_snapshot(sim.state),sim.state['teams'],sim.events[cursor:],actor)
        results.append({'action':action,'decision':decision,'marks_before':mark,
                        'marks_after':sim.state['players']['P1']['marks']['椎'],'events':sim.events[cursor:]})
        save()
        print(json.dumps({'action':action,'enemy_hp':sim.state['players']['P2']['hp']},ensure_ascii=True),flush=True)
        if action['type']=='end_play_phase':break
except AIError as e:error=str(e)
finally:save()
print(json.dumps({'won':not sim.state['players']['P2']['alive'],'error':error},ensure_ascii=True),flush=True)
