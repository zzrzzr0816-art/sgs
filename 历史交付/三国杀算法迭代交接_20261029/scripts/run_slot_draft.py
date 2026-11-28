"""Actual four-provider limited-slot draft; persist each validated action."""
import argparse
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.slot_draft import SlotDraft,SlotDraftPolicy
from decision_engine.seat_draft import SEATS,TEAMS
from decision_engine.model_policy import AIConfig,ChatProvider,AIError
from decision_engine.rules import RuleLibrary

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--seed',type=int,default=20261006)
    parser.add_argument('--resume',type=Path)
    args=parser.parse_args()
    prior=json.loads(args.resume.read_text(encoding='utf-8')) if args.resume else None
    if prior:args.seed=prior['seed']
    stem=f'五框换将LLM选将_{args.seed}_{datetime.now():%H%M%S}'
    path=args.resume if prior else ROOT/'logs'/f'{stem}.json';md=path.with_suffix('.md')
    pool=[e['general_id'] for e in json.loads((ROOT/'docs/general-catalog.json').read_text(encoding='utf-8'))['entries']]
    config=replace(AIConfig.from_env(max_calls=8),reasoning_timeout_seconds=240,reasoning_max_tokens=32768 if prior else 16384)
    library=RuleLibrary(ROOT/'generals')
    policies={s:SlotDraftPolicy(s,ChatProvider(replace(config)),library) for s in SEATS}
    draft=SlotDraft(policies,pool,args.seed)
    names={g:policies['P1'].catalog.entry(g)['name'] for g in pool}
    initial=json.loads(json.dumps(draft.slots));error=None
    resume_errors=[]
    if prior:
        if prior['complete']:raise AIError('slot_draft_already_complete')
        initial=prior['initial_slots'];resume_errors=prior.get('resume_errors',[])
        if prior['error']:resume_errors.append(prior['error'])
        for field,key in [('slots','current_slots'),('removed','removed'),('ready','ready'),('picks','picks'),('events','events'),('results','results')]:
            setattr(draft,field,deepcopy(prior[key]))
        draft.cursor=prior.get('cursor',0)
        for ev in draft.events:
            if ev['stage']=='review':draft.intents[ev['seat']]=ev['decision']['team_intent']
        for s,p in policies.items():
            p.audit=deepcopy(prior['audit'][s]);p.provider.calls=prior['calls'][s]
            p.provider.total_usage=deepcopy(prior['usage'][s]);p.provider.failures=deepcopy(prior['failures'][s])
    def save():
        report={'seed':args.seed,'catalog_count':len(pool),'complete':draft.complete,'error':error,'cursor':draft.cursor,'resume_errors':resume_errors,
            'teams':TEAMS,'initial_slots':initial,'current_slots':draft.slots,'removed':draft.removed,
            'ready':draft.ready,'picks':draft.picks,'events':draft.events,'results':draft.results,
            'rules':'每座位5框，每框换一次；队内共享互选；旧将废弃；敌方框和行为隐藏；全场不同版本ID。首批及替换预抽互不重复。',
            'calls':{s:p.provider.calls for s,p in policies.items()},
            'usage':{s:p.provider.total_usage for s,p in policies.items()},
            'failures':{s:p.provider.failures for s,p in policies.items()},
            'audit':{s:p.audit for s,p in policies.items()},
            'limitations':'仅选将测试，不是对局胜率证明。全部351将随机抽取；技能未实现不影响选将资格。性别未知，不补写。'}
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        lines=['# 五框一次换将：四个独立LLM选将实测','',f'种子：{args.seed}；将池：{len(pool)}；阵营：1/4对2/3。',
            '每人5框，队内共享10框，每框可换一次；最多先后20人，旧将不能重选。换将前不知道新将是谁。敌方候选与决策不传给模型；本日志汇总供用户审阅。','',
            '## 初始候选','']
        for s in SEATS:lines += [f"- {s}："+'；'.join(f"{r['slot_id']} {names[r['general_id']]}" for r in initial[s])]
        lines += ['','## 换将与选择日志','']
        for i,event in enumerate(draft.events,1):
            s=event['seat'];decision=event['decision'];meta=event['provider']
            lines += [f'### {i}. {s} '+('评估换将' if event['stage']=='review' else '确认选将'),'',
                f"模型：{meta.get('returned_model')}；推理：{meta.get('reasoning_effort')}；耗时：{meta.get('elapsed_ms',0)/1000:.1f}秒。"]
            if event['stage']=='review':
                lines += [decision['reason_short'],'','队内意图：'+decision['team_intent']]
                if not event['changes']:lines += ['决定：保留当前框，结束自己的换将。']
                for c in event['changes']:lines += [f"- {c['slot_id']}：{names[c['old']]} → {names[c['new']]}；旧将不可再选。"]
                if event.get('forced_ready_reason'):lines += ['全部5框换将次数已耗尽，规则自动结束该座位换将。']
            else:
                lines += [f"选择：**{event['name']}**（来自{event['slot_owner']}的框）。",'',event['analysis']['reason_short'],
                    '团队计划：'+event['analysis']['team_plan'],'配合：'+event['analysis']['synergy'],'时机：'+event['analysis']['timing'],'风险：'+event['analysis']['risk']]
                for c in decision['ranked_choices']:lines += [f"- 备选比较 {names[c['general_id']]}：{c['reason_short']}"]
            lines += ['']
        lines += ['## 结果','']
        for team in TEAMS:lines += ['＋'.join(f'{s} {names[draft.picks[s]] if s in draft.picks else "未确认"}' for s in team)]
        lines += ['',f"状态：{'选将完成' if draft.complete else '尚未完成'}；API调用{sum(report['calls'].values())}次；错误：{error or '无'}。",'',report['limitations']]
        if resume_errors:lines += ['', '恢复记录：'+ '；'.join(resume_errors)+'。失败请求未执行选将；从原候选与已确认状态恢复，仅补未完成的选择。']
        md.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    save();print(json.dumps({'log':str(md),'starting':True},ensure_ascii=True),flush=True)
    try:
        while not draft.complete:
            event=draft.step();save()
            print(json.dumps({k:event[k] for k in ['stage','seat'] }|{'action':event['decision'].get('action'),'name':event.get('name'),'rerolled':len(event.get('changes',[]))},ensure_ascii=True),flush=True)
    except AIError as exc:error=str(exc)
    finally:save()
    print(json.dumps({'complete':draft.complete,'error':error,'log':str(md),'picks':{s:names[g] for s,g in draft.picks.items()}},ensure_ascii=True),flush=True)
    return 0 if draft.complete else 1

if __name__=='__main__':raise SystemExit(main())
