"""Four independent LLMs refresh opening hands against public enemy skill texts."""
import argparse
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import re
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.mulligan import MulliganRules,MulliganPolicy,MulliganSession
from decision_engine.model_policy import AIConfig,ChatProvider,AIError
from decision_engine.match_demo import initial_state,card_label
from decision_engine.rules import RuleLibrary
from decision_engine.seat_draft import SEATS,TEAMS

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--draft-log',type=Path,default=ROOT/'logs/五框换将LLM选将_20261006_115242.json')
    parser.add_argument('--seed',type=int,default=20261008)
    parser.add_argument('--resume',type=Path)
    parser.add_argument('--fixture',choices=['random','p1_four_wine'],default='random')
    parser.add_argument('--only-seat',choices=SEATS)
    parser.add_argument('--old-card-policy',choices=['return_before_draw','return_after_draw','discard_before_draw'],default='return_after_draw')
    args=parser.parse_args()
    prior=json.loads(args.resume.read_text(encoding='utf-8')) if args.resume else None
    if prior:
        args.seed=prior['seed'];args.draft_log=Path(prior['draft_log']);args.old_card_policy=prior['rules']['old_card_policy']
        args.fixture=prior.get('fixture','random')
        participants=prior.get('participants',list(SEATS))
        args.only_seat=participants[0] if len(participants)==1 else None
    draft=json.loads(args.draft_log.read_text(encoding='utf-8'))
    if not draft['complete'] or set(draft['picks'])!=set(SEATS):raise AIError('mulligan_requires_completed_draft')
    config=replace(AIConfig.from_env(max_calls=4),reasoning_timeout_seconds=240,reasoning_max_tokens=32768)
    library=RuleLibrary(ROOT/'generals')
    policies={s:MulliganPolicy(s,ChatProvider(replace(config)),library) for s in SEATS}
    state=initial_state(args.seed);state['current_phase']='opening_hand_refresh'
    names={}
    for s,gid in draft['picks'].items():
        e=policies[s].source.entry(gid);names[s]=e['name']
        hp,max_hp=map(int,re.match(r'(\d+)/(\d+)',e['source_stats']['initial_hp_and_max']).groups())
        state['players'][s].update(general_id=gid,hp=hp,max_hp=max_hp,armor=0)
        state['players'][s].pop('gender',None)
    rules=MulliganRules('seat','whole',args.old_card_policy)
    if not prior and args.fixture=='p1_four_wine':
        stock=state['deck']+[c for h in state['hands'].values() for c in h]
        wine=[c for c in stock if c['name']=='酒'][:4]
        if len(wine)!=4:raise AIError('fixture_requires_four_physical_wine_cards')
        used={c['uid'] for c in wine};stock=[c for c in stock if c['uid'] not in used]
        state['hands']['P1']=wine
        for s in ('P2','P3','P4'):
            count=5 if s=='P4' else 4;state['hands'][s]=stock[:count];del stock[:count]
        state['deck']=stock
    if prior:state=deepcopy(prior['final_state'])
    session=MulliganSession(state,policies,rules,args.seed+1000003)
    if args.only_seat:
        session.finished={s:s!=args.only_seat for s in SEATS}
    initial=json.loads(json.dumps(state));error=None
    stem=f'三次整手刷新LLM反制_{args.seed}_{datetime.now():%H%M%S}'
    path=args.resume if prior else ROOT/'logs'/f'{stem}.json';md=path.with_suffix('.md')
    resume_errors=[]
    if prior:
        if prior['complete']:raise AIError('mulligan_already_complete')
        initial=deepcopy(prior['initial_state']);session.used=deepcopy(prior['used']);session.finished=deepcopy(prior['finished'])
        session.events=deepcopy(prior['events']);session.cursor=prior.get('cursor',0)
        if prior.get('random_state'):
            rs=prior['random_state'];session.random.setstate((rs[0],tuple(rs[1]),rs[2]))
        for e in session.events:session.intents[e['seat']]=e['decision']['team_intent']
        resume_errors=deepcopy(prior.get('resume_errors',[]))
        if prior['error']:resume_errors.append(prior['error'])
        for s,p in policies.items():
            p.audit=deepcopy(prior['audit'][s]);p.provider.calls=prior['calls'][s];p.provider.total_usage=deepcopy(prior['usage'][s])
            p.provider.failures=deepcopy(prior['failures'][s]);p.invalid_outputs=deepcopy(prior.get('invalid_outputs',{}).get(s,[]))
    def save():
        report={'complete':session.complete,'error':error,'draft_log':str(args.draft_log),'seed':args.seed,
            'fixture':args.fixture,'participants':[args.only_seat] if args.only_seat else list(SEATS),
            'rules':rules.__dict__,'old_card_policy_evidence':'local_test_assumption_user_only_specified_random',
            'names':names,'initial_state':initial,'final_state':state,'used':session.used,'cursor':session.cursor,
            'random_state':session.random.getstate(),'resume_errors':resume_errors,
            'finished':session.finished,'events':session.events,'audit':{s:p.audit for s,p in policies.items()},
            'calls':{s:p.provider.calls for s,p in policies.items()},'usage':{s:p.provider.total_usage for s,p in policies.items()},
            'failures':{s:p.provider.failures for s,p in policies.items()},
            'invalid_outputs':{s:p.invalid_outputs for s,p in policies.items()},
            'scope':'仅开局手牌反制决策；敌方武将公开但手牌隐藏。所选技能不表示已接入完整对局；未验证胜率。'}
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        lines=['# 三次整手刷新：LLM针对敌方技能的开局决策','',
            '起手类型：'+('随机抽牌' if args.fixture=='random' else '人工合法弱起手：P1四张酒，仍遵守黄金牌库160张实体守恒；不是随机样本')+'；测试座位：'+(args.only_seat or '四座位')+'。',
            '每人3次，每次整手刷新，新牌随机。旧牌采用本地测试假设：'+args.old_card_policy+'；先摸新牌再返还旧牌时不会立即抽回本次旧牌。',
            '敌方将全部公开，敌方手牌与牌堆顺序不传给模型。自己和队友手牌可见。下方完整手牌日志仅供用户审阅。','',
            '## 阵容与初始手牌','']
        for s in SEATS:
            p=state['players'][s];lines += [f"- {s} {names[s]}（{p['hp']}/{p['max_hp']}）："+'、'.join(map(card_label,initial['hands'][s]))]
        lines += ['','## 刷新决策','']
        for i,e in enumerate(session.events,1):
            meta=e['provider'];decision=e['decision']
            lines += [f"### {i}. {e['seat']} {names[e['seat']]}：{'整手刷新' if decision['action']=='refresh' else '保留并结束刷新'}",'',
                decision['reason_short'],'','队内计划：'+decision['team_intent'],
                f"剩余机会：{e['remaining_chances']}；模型：{meta.get('returned_model')}；推理：{meta.get('reasoning_effort')}。"]
            if decision['action']=='refresh':
                lines += ['旧牌：'+'、'.join(map(card_label,e['old_hand_cards'])),'新牌：'+'、'.join(map(card_label,e['new_hand_cards']))]
                if e['remaining_chances']==0:lines += ['规则：3次刷新全部耗尽，接受当前手牌。']
            lines += ['']
        lines += ['## 最终手牌','']
        for s in SEATS:lines += [f"- {s} {names[s]}："+'、'.join(map(card_label,state['hands'][s]))+f"；已刷新{session.used[s]}次。"]
        lines += ['',f"状态：{'所测座位完成' if session.complete else '未完成'}；API请求{sum(report['calls'].values())}次；错误：{error or '无'}。",'',report['scope']]
        if resume_errors:lines += ['', '恢复记录：'+ '；'.join(resume_errors)+'。失败请求未刷新手牌、未消耗游戏刷新次数，从已保存原状态继续。']
        md.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    save();print(json.dumps({'starting':True,'log':str(md)},ensure_ascii=True),flush=True)
    try:
        while not session.complete:
            e=session.step();save()
            print(json.dumps({'seat':e['seat'],'action':e['decision']['action'],'remaining':e['remaining_chances']},ensure_ascii=True),flush=True)
    except AIError as exc:error=str(exc)
    finally:save()
    print(json.dumps({'complete':session.complete,'error':error,'used':session.used,'log':str(md)},ensure_ascii=True),flush=True)
    return 0 if session.complete else 1

if __name__=='__main__':raise SystemExit(main())
