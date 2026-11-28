import json
from collections import Counter
from pathlib import Path
import sys

def main():
    path=Path(sys.argv[1]);r=json.loads(path.read_text(encoding='utf8'))
    initial=r['steps'][0]['observation']['players'];hp={p:d['hp'] for p,d in initial.items()}
    teams={p:d['team'] for p,d in initial.items()}
    damage=[]
    for e in r['events']:
        if e['event_type']=='HP_CHANGE' and not e['cancelled']:hp[e['target']]+=e['payload'].get('actual_delta',0)
        if e['event_type']=='DAMAGE' and not e['cancelled'] and e['payload'].get('final_amount',0)>0:damage.append(e)
    friendly=[e for e in damage if e.get('source') in teams and e['source']!=e['target'] and teams[e['source']]==teams[e['target']]]
    decisions=[s for s in r['steps'] if s['driver']=='ALGORITHM']
    legal=all(s['action'] in s['legal_actions'] for s in r['steps'])
    alive=all(s['observation']['players'][s['actor']]['alive'] for s in r['steps'])
    counts=Counter(s['action']['type'] for s in r['steps'])
    check={'status':r['status'],'winner':r['match']['winner'],'final_hp':hp,'all_actions_legal':legal,
           'all_actors_alive':alive,'replay_equal':r['replay_equal'],'friendly_damage':len(friendly),
           'action_counts':dict(counts),'all_decision_families_evaluated':all(s.get('candidate_scope')!='LEGAL_STRATEGY_SUBSET' and not s['evaluation'].get('candidate_scope') and s['evaluation']['family_count']==s['evaluation']['evaluated_families'] for s in decisions),
           'strategy_accuracy':'NOT_MEASURED','model_calls':0}
    path.with_name('验收.json').write_text(json.dumps(check,ensure_ascii=False,indent=2),encoding='utf8')
    summary=r['summary']
    names={f'P{i+1}':str(t).split('/')[-1] for i,t in enumerate(r['templates'])}
    lines=['# 纯算法进攻与手牌推测对局','',
      f"状态：{r['status']}；胜方：队伍{r['match']['winner']}；{r['turns']}回合；{len(r['steps'])}行动；回放一致：{r['replay_equal']}。",
      f"阵容：P1{names['P1']}＋P4{names['P4']} 对 P2{names['P2']}＋P3{names['P3']}。",f'最终体力：{hp}。',
      f"算法选择：{len(decisions)}次；中位耗时{summary['median_ms']/1000:.3f}秒；最大{summary['max_ms']/1000:.3f}秒；整局{r.get('total_wall_seconds',r['wall_seconds']):.3f}秒。",
      f"全部动作合法：{legal}；全部行动者存活：{alive}；己方相互实际伤害：{len(friendly)}次。",
      f"预算截断决策：{summary['truncated_decisions']}次。全部根动作类别均完成搜索：{check['all_decision_families_evaluated']}；只展开代表候选，不能保证最优。",
      '只使用公开信息建立手牌假设。推测概率尚未校准。此盘不报告策略准确率或胜率；未调用模型。','',
      '## 伤害记录','', '|事件|来源|目标|伤害|技能|','|---|---|---|---|---|']
    for e in damage:lines.append(f"|{e['event_id']}|{e.get('source')}|{e['target']}|{e['payload'].get('final_amount')}|{e.get('skill')}|")
    lines+=['','## 行动记录','', '|步|回合|玩家|动作|参数|决策毫秒|','|---|---|---|---|---|---|']
    for s in r['steps']:
        a=s['action'];params=json.dumps(a['parameters'],ensure_ascii=False,separators=(',',':')).replace('|','\\|')
        lines.append(f"|{s['number']}|{s['turn']}|{s['actor']}|{a['type']}|{params}|{s.get('evaluation',{}).get('elapsed_ms','')}|")
    lines+=['','## 决策说明','', '以下为公开信息下的假设评分，不是已发生结果。完整候选与各样本动作链保存在对局.json。','',
            '|步|预估得分|预估净收益|截断候选数|','|---|---|---|---|']
    for s in decisions:
        d=s['evaluation']
        lines.append(f"|{s['number']}|{d.get('selected_score')}|{d.get('selected_expected_gain','未记录')}|{d['truncated_candidates']}|")
    path.with_name('对局日志.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps(check,ensure_ascii=False))

if __name__=='__main__':main()
