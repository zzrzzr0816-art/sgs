"""Run four isolated team-private ballots, resolving global uniqueness server-side."""
import json
import sys
from dataclasses import replace
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.seat_draft import SeatDraftPolicy,FourSeatDraft,SEATS,TEAMS
from decision_engine.model_policy import AIConfig,ChatProvider,AIError
from decision_engine.rules import RuleLibrary

manifest=json.loads((ROOT/'docs/general-catalog.json').read_text(encoding='utf-8'))
pool=[e['general_id'] for e in manifest['entries']]
library=RuleLibrary(ROOT/'generals');config=AIConfig.from_env(max_calls=1)
# Full-catalog requests need more inference time than small in-game windows.
config=replace(config,reasoning_timeout_seconds=max(config.reasoning_timeout_seconds,300))
policies={s:SeatDraftPolicy(s,ChatProvider(replace(config)),library) for s in SEATS}
draft=FourSeatDraft(policies,pool);error=None
def save():
    output={'pool_count':len(pool),'draft_order':list(SEATS),'teams':[list(t) for t in TEAMS],
            'rules':'全库无禁将；仅队友可见队友选将；全场同一版本ID不重复；四个独立provider；后台依各自4项偏好顺序解决重复，不反馈敌方占用。',
            'complete':len(draft.results)==4,'selections':draft.results,'error':error,
            'usage_by_seat':{s:p.provider.total_usage for s,p in policies.items()},
            'failures_by_seat':{s:p.provider.failures for s,p in policies.items()},
            'audit_by_seat':{s:p.audit for s,p in policies.items()},
            'limitations':'全库理论选将，不是四个已可执行武将的对局；未知体力/性别及模式专属效果不补写；无真实胜率证明。'}
    (ROOT/'logs/四座位独立LLM选将.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# 全库四座位独立LLM选将','',f'将池：{len(pool)}名武将。1/4对2/3，全场不同将。按1→2→3→4提交独立偏好，仅队友间可见已确认队友选将。',
           '每个座位一个独立API请求，提交4项排序；后台选其第一个未重复候选。敌方身份、敌方占用后的候选缺口、拒绝信息及其他座位分析均不传给模型。此日志供用户审阅，汇总内容不传给玩家模型。','']
    for r in draft.results:
        lines += [f"## {r['seat']}：{r['name']}",'',r['analysis']['reason_short'],'',
                  '团队计划：'+r['analysis']['team_plan'],'',
                  f"确认为该座位第{r['accepted_preference_rank']}偏好；模型：{r['provider'].get('returned_model')}；推理强度：{r['provider'].get('reasoning_effort')}；耗时：{r['provider'].get('elapsed_ms',0)/1000:.1f}秒。",'']
        for c in r['submitted_preferences']:
            name=next(e['display_name'] for e in manifest['entries'] if e['general_id']==c['general_id'])
            lines += [f"- 比较 {name}（{'、'.join(c['skill_evidence'])}）：{c['synergy']}；时机：{c['timing']}；风险：{c['risk']}"]
        lines += ['']
    lines += [f"状态：{'四座位选择完成' if output['complete'] else '尚未完成'}；错误：{error or '无'}。",'',output['limitations']]
    (ROOT/'logs/四座位独立LLM选将.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
save()
try:
    for seat in SEATS:
        team=next(t for t in TEAMS if seat in t)
        print(json.dumps({'starting':seat,'visible_pool':len(pool)-sum(s in team for s in draft.accepted_picks)},ensure_ascii=True),flush=True)
        result=draft.step();save()
        print(json.dumps({'seat':seat,'name':result['name'],'general_id':result['general_id']},ensure_ascii=True),flush=True)
except AIError as e:error=str(e)
finally:save()
print(json.dumps({'complete':len(draft.results)==4,'error':error},ensure_ascii=True),flush=True)
