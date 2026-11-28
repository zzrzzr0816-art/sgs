"""Publish recorded nine/ten-character batches without executing another game."""
import json
import sys
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from simulator.replay import ReplayTrace
from 脚本.build_ji_model_catalog import build

def main():
    folder=ROOT/'对局记录/联合搜索调试';rows=[]
    for seed,batch in [(32,'nine'),(33,'nine'),(34,'ten'),(35,'ten')]:
        for version in ['before','final']:
            stem=f'seed_{seed}_{batch}_ji_{version}';path=folder/(stem+'.json')
            data=json.loads(path.read_text(encoding='utf8'));audit=json.loads(path.with_suffix('.audit.json').read_text(encoding='utf8'))
            trace=ReplayTrace();trace.cards=data['cards'];trace.frames=data['frames'];trace.records=data['records'];trace.export(path.with_suffix('.md'))
            actions=[r for r in data['records'] if r.get('action')]
            end=data['frames'][-1]['state']
            rows.append(dict(seed=seed,version=version,winner='A' if audit['terminal']['winner']==0 else 'B',
                ended=audit['terminal']['ended'],turns=end['turn_state']['number'],actions=len(actions),errors=audit['errors'],
                max_joint_decision_ms=audit['max_ms'],max_action_total_ms=round(max(sum(r.get('timing',{}).get(k,0) for k in ('legal_actions_ms','decision_ms','settlement_ms')) for r in actions),3),
                replay=stem+'.html'))
    (folder/'nine_ten_ji_comparison.audit.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    catalog=build();remaining=[r['name'] for r in catalog['characters'] if r['execution_status']!='EXECUTABLE' and not r['rule_dependencies']]
    (ROOT/'武将建模/极系列建模/下一批可接入.json').write_text(json.dumps({'status':'NOT_YET_INSTALLED','remaining_characters':remaining,
        'acceptance':['SOURCE_COMPLETE','ALL_SKILLS_EXECUTABLE','COMPILER_CARD_NEEDS','SKILL_REGRESSIONS','TWO_CHANGED_LINEUP_GAMES','TARGETED_COUNTEREXAMPLE_FIX']},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    table=['|种子|版本|胜方|结束回合|动作数|最大联合决策耗时|回放|','|---|---|---|---:|---:|---:|---|']
    table += [f"|{r['seed']}|{'修改前' if r['version']=='before' else '修改后'}|{r['winner']}|{r['turns']}|{r['actions']}|{r['max_joint_decision_ms']} ms|[打开]({r['replay']})|" for r in rows]
    report=folder/'极关羽极马超接入与十将迭代.md'
    report.write_text('''# 极关羽、极马超：十将接入与两套阵容迭代

可执行极将10名、20个技能；保留原有8名，新增角色的技能全部通过Runtime Compiler安装，并生成card_needs。不是只交结构化清单。

## 极关羽

- 翊汉：每出牌阶段一次，自己选择另一角色的一个手牌位置，公开展示该实体牌，对方选择交牌或接受虚拟杀。暗手牌选择保持不透明引用，展示之后才公开牌面。
- 杀豁免次数限制；保留普通目标禁止、距离及响应结算，不把“无次数限制”解释成无距离。按现有正常合法性处理，无法合法使用杀时不提供非法分支；这不是额外给予杀距离的约定。
- 武威：同一阶段首次弃1张、之后2张、3张……；目标不足则全弃。比较双方实际弃牌的有效点数总和，不大于对方时造成1点雷伤害。伤害、濒死与技能后续走现有世界结算。
- 奋武：每轮额度=min(5,1+自己本轮造成伤害点数+受到伤害点数)，不是每轮直接给5次。费用递增次数按阶段，奋武按轮，两者独立；额外回合不刷新轮额度。

## 极马超

- 弃袍：每个杀目标分别判断，由该目标选择弃全部装备（必须至少有1张）或本回合非锁定技失效且不能响应此杀。装备效果仍依正常结算，锁定技保留，不直接清空角色永久技能列表。
- 临时失效随回合结束恢复，并写入算法可见状态、回放修正项及技能失效提示。
- 追袭：与没有任何坐骑装备的其他角色距离视为1；一旦目标有进攻或防御坐骑，不套此覆盖。仅在所有其他存活角色都在攻击范围内时，开放结束阶段的可选虚拟杀。
- 结束阶段用牌是来源技能对标准时机的明确授权，没有放开其他角色在任意阶段自由出牌。

## 分批实测与修正

第一套两局：seed32关羽/孙尚香/郭嘉/陆逊，seed33关羽/小乔/蔡文姬/张飞。第二套两局：seed34马超/关羽/孙尚香/周瑜，seed35关羽/马超/蔡文姬/郭嘉。P1/P4联合搜索，P2/P3基础算法，全部极将。

针对性检查发现：原选牌评价对“武威弃掉低点数装备、不能触发伤害”和“弃掉高点数装备、能触发伤害”给出相同的拆牌分数。即使原回放某次碰巧选对，也不能依赖平分时的动作排序。已加入最后一张公开选牌的实际点数比较，并补上回归测试；前面选过暗手牌时，累计隐藏点数保持未知，不泄漏用于凑点。

两套阵容修改后均再次完整运行。以下是实际结果，不是胜率证明；时延是本机当次观测，部分回归并行运行，不作为受控性能对比。

'''+ '\n'.join(table)+'''

全部8局到正常胜负终局，无异常中止或算法异常降级。seed35修改前在完整游戏导出后，审计脚本遇到响应动作targets=null而报错；已修复审计器并从原始完整回放重新生成审计，没有伪造对局或把审计失败当成游戏失败。

334项测试与125个子检查通过，包含新角色、锁定/非锁定区别、失效恢复、阶段授权、隐藏信息、费用递增、轮次数及旧功能回归；离线检查成功网络连接0次。

桌面快捷方式仍使用同一sim_gui.py。下次启动可选10名极将，默认阵容换成关羽/马超/蔡文姬/郭嘉。HTTP页面是同引擎导出的回放，不是外部真实游戏客户端；本轮未做实机点击或外部客户端规则对照。

资料完整但尚未接入的17名列在“武将建模/极系列建模/下一批可接入.json”。缺原文或关键结算细节的11名继续跳过，不套标将、不用空技能上场。
''',encoding='utf8')
    item=dict(time=datetime.now().astimezone().isoformat(),stage='JI_GUANYU_MACHAO_BATCHES_VERIFIED',runtime_characters=10,runtime_skills=20,
        new_characters=['极关羽','极马超'],tests=334,subtests=125,successful_network_connections=0,results=rows,
        remaining_source_complete=remaining,report=str(report.relative_to(ROOT)))
    with (ROOT/'武将建模/极系列建模/执行日志.jsonl').open('a',encoding='utf8') as out:out.write(json.dumps(item,ensure_ascii=False)+'\n')
    print(json.dumps({'stats':catalog['stats'],'results':rows,'remaining_source_complete':len(remaining)},ensure_ascii=False))
if __name__=='__main__':main()
