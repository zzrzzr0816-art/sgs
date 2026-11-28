"""Actual independent high-thinking LLM players; exact drafted skills and golden deck."""
import argparse
from copy import deepcopy
from dataclasses import replace
from itertools import combinations
import json
from math import comb
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.match_demo import initial_state,card_label
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,AIError
from decision_engine.resolution import ResolutionSimulator
from decision_engine.reward import public_snapshot,settled_reward
from decision_engine.rules import RuleLibrary
from decision_engine.fast_providers import fast_config

parser=argparse.ArgumentParser()
parser.add_argument('--seed',type=int,default=20261006)
parser.add_argument('--max-turns',type=int,default=40)
parser.add_argument('--max-calls',type=int,default=200)
parser.add_argument('--resume',action='store_true')
parser.add_argument('--lineup',choices=['drafted','jiao_zhen'],default='drafted')
parser.add_argument('--action-seconds',type=float,default=7)
parser.add_argument('--provider',choices=['deepseek','groq','cerebras'],default='deepseek')
args=parser.parse_args()
if not 1<=args.action_seconds<=10:parser.error('action-seconds必须在1至10之间')
log_name='选将阵容实战_20261006' if args.lineup=='drafted' else f'界甄姬界张角_对孙权张飞_{args.seed}'
if args.action_seconds!=10:log_name+=f'_{args.action_seconds:g}秒行动'
if args.provider!='deepseek':log_name+='_'+args.provider
log_path=ROOT/'logs'/f'{log_name}.json';md_path=log_path.with_suffix('.md')
if args.lineup=='jiao_zhen' and log_path.exists() and not args.resume:raise ValueError('已有本局日志，请续跑或使用不同种子')
draft=json.loads((ROOT/'logs/四座位独立LLM选将.json').read_text(encoding='utf-8'))
if not draft['complete'] or draft['error']:raise ValueError('选将尚未完成')
names={r['seat']:r['name'] for r in draft['selections']}
initial=initial_state(args.seed)
if args.lineup=='drafted':
    for r in draft['selections']:initial['players'][r['seat']]['general_id']=r['general_id']
# Source lacks HP/gender tables; use explicit, documented test parameters.
for p in initial['players'].values():p.update(hp=4,max_hp=4,gender='male')
if args.lineup=='jiao_zhen':
    names={'P1':'界甄姬','P2':'孙权','P3':'张飞','P4':'界张角'}
    for pid,gid in zip(names,('boundary.界甄姬','standard.sun_quan','standard.zhang_fei','boundary.界张角')):
        initial['players'][pid]['general_id']=gid
    # HP verified against the two supplied portraits (three green pips each).
    for pid in ('P1','P4'):initial['players'][pid].update(hp=3,max_hp=3)
    initial['players']['P1']['gender']='female'
limitations=('离线用户文本规则测试，非真实客户端。四人体力上限4、性别统一male为测试参数，非武将官方数据；救援顺序P1→P2→P3→P4。'
    if args.lineup=='drafted' else '离线用户文本规则测试，非真实客户端。界甄姬、界张角按文件夹截图设3血，孙权、张飞设4血；性别测试配置甄姬female、其余male。鬼道获原判定牌按本轮用户确认。对手技能无强命，黄金牌库中的贯石斧等装备照常存在；救援顺序P1→P2→P3→P4。')
sim=ResolutionSimulator(initial)
library=RuleLibrary(ROOT/'generals')
config=(replace(AIConfig.from_env(max_calls=args.max_calls),action_budget_seconds=args.action_seconds)
        if args.provider=='deepseek' else fast_config(args.provider,args.max_calls,args.action_seconds))
# One high-thinking request per substantive choice. Internal reasoning remains enabled.
policies={p:ModelPolicy(ChatProvider(replace(config)),library,planning=False,reasoning=True) for p in names}
cards={c['uid']:c for h in initial['hands'].values() for c in h}
cards.update({c['uid']:c for c in initial['deck']})
actions=[];history=[];turns=0;step=0;seen=[];stage='begin';discard_selected=[];shuffle_count=0;error=None
initial_public=public_snapshot(initial)
if args.resume:
    prior=json.loads(log_path.read_text(encoding='utf-8'))
    if prior['initial_state']!=initial:raise ValueError('续跑初始状态不同')
    c=prior['checkpoint'];sim.state=c['state'];sim.stack=c['stack'];sim.status=c['status'];sim.serial=c['serial'];sim.events=prior['events'];sim.missing_fields=c['missing_fields']
    sim._use_records={k:{**v,'targets':set(v['targets'])} for k,v in c['use_records'].items()}
    actions=prior['actions'];history=c['history'];turns=c['turns'];step=c['step'];seen=c['seen'];stage=c['stage'];discard_selected=c['discard_selected'];shuffle_count=c['shuffle_count']
    for pid,p in policies.items():
        old=prior['model_by_player'][pid];p.audit=old['audit'];p.intent=old['intent']
        p.provider.calls=old['calls'];p.provider.total_usage=old['usage'];p.provider.failures=old['failures']

PUBLIC_EVENTS={'turn_started','prepare_phase_started','judge_phase_started','draw_phase_started','play_phase_started',
    'phase_skipped','card_using','card_played','card_recast','damage_after','hp_lost','hp_recovered','player_died','game_over',
    'skill_activated','skill_triggered','skill_status_changed','damage_transferred','mouyi_finished','mark_changed',
    'card_effect_invalid','trick_cancelled','response_forbidden','equipment_equipped','equipment_lost','cards_drawn',
    'cards_discarded','card_obtained','cards_given','card_revealed','harvest_revealed','judge_revealed','judge_replaced','judge_finished','chain_changed','deck_reshuffled','turn_finished'}
def public_events(events):
    rows=[]
    for e in events:
        if e['timing_id'] not in PUBLIC_EVENTS:continue
        row={k:e[k] for k in ('timing_id','actor','source','target','card_name','amount','phase','source_skill','source_equipment',
                              'reason','mark','before','after','nonlocked_disabled','expires','source_choice','target_choice','success','count','from_target') if k in e}
        if 'card_uids' in e:
            row['count']=len(e['card_uids'])
            if e['timing_id'] not in {'cards_drawn','cards_given'} and not e.get('hidden_transfer'):
                row['revealed_cards']=[card_label(cards[u]) for u in e['card_uids']]
        rows.append(row)
    return rows
def conserve():
    ids=[c['uid'] for z in ('deck','discard','processing','harvest_pool','skill_reveal_pool') for c in sim.state.get(z,[])]
    ids += [c['uid'] for h in sim.state['hands'].values() for c in h]
    ids += [c['uid'] for p in sim.state['players'].values() for z in ('equipment','judgment') for c in p[z]]
    if len(ids)!=160 or set(ids)!=set(cards):raise AssertionError('黄金牌库160实体守恒失败')
def save():
    conserve()
    winning=next((team for team in sim.state['teams'] if any(sim.state['players'][p]['alive'] for p in team)),None) if sim.status=='game_over' else None
    output={'initial_state':initial,'final_state':sim.state,'status':sim.status,'stop_reason':error,
            'winning_team':winning,'turn_count':turns,'actions':actions,'events':sim.events,
            'model_by_player':{pid:{'calls':p.provider.calls,'usage':p.provider.total_usage,'failures':p.provider.failures,'audit':p.audit,'intent':p.intent} for pid,p in policies.items()},
            'team_rewards':[{'team':team,'result':settled_reward(initial_public,public_snapshot(sim.state),team,sim.events)} for team in sim.state['teams']],
            'verification':{'golden_card_entities':160,'card_conservation':True,'decision_mode':'four_isolated_deadline_players',
                            'action_budget_seconds':args.action_seconds,'heuristic_fallback':any(r['decision']['source']=='deadline_fallback' for r in actions)},
            'checkpoint':{'state':sim.state,'stack':sim.stack,'status':sim.status,'serial':sim.serial,'missing_fields':sim.missing_fields,
                          'use_records':{k:{**v,'targets':list(v['targets'])} for k,v in sim._use_records.items()},
                          'history':history,'turns':turns,'step':step,'seen':seen,'stage':stage,'discard_selected':discard_selected,'shuffle_count':shuffle_count},
            'limitations':limitations,'lineup':args.lineup,'seed':args.seed}
    log_path.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# 选将阵容：真实LLM 2v2实战日志','',f'种子：{args.seed}；黄金牌库160张；P1/P4 对 P2/P3。',
           f'四个玩家独立ModelPolicy与API调用，每次行动预算{args.action_seconds:g}秒；唯一合法动作自动执行，超时或无效输出使用明确标注的合法应急动作。',
           '选将时仅队友互见；进入对局后四名武将及技能公开。队友手牌可见，敌方手牌与牌堆顺序隐藏。',
           ('DeepSeek默认使用非思考模式和精简局面；其他服务使用low短推理。记录简短理由，不保存内部思维链。'),
           output['limitations'],'','## 初始阵容与手牌','']
    for pid,p in initial['players'].items():lines.append(f"- {pid} {names[pid]}：{p['hp']}/{p['max_hp']}体力；"+'、'.join(card_label(c) for c in initial['hands'][pid]))
    lines += ['','## 对局过程','']
    for i,r in enumerate(actions,1):
        a=r['action'];d=r['decision'];actor=a['actor'];target='、'.join(p+' '+names[p] for p in a.get('targets',[]))
        choice=a.get('effective_card_name') or a.get('option') or a['type']
        text=f"{i}. 第{r['turn']}回合，{actor} {names[actor]}：{choice}"+(f'，目标 {target}' if target else '')
        if a.get('source_skill'):text+='；技能 '+a['source_skill'].split('.')[-1]
        uids=a.get('subcards') or ([a['card_uid']] if a.get('card_uid') else ([a['selected_uid']] if a.get('selected_uid') else []))
        if uids:text+='；选牌 '+ '、'.join(card_label(cards[u]) for u in uids)
        lines += [text+'。',f"   决策：{d['source']}；{d['reason_short']}"]
        if 'action_elapsed_ms' in d:lines.append(f"   决策耗时：{d['action_elapsed_ms']/1000:.3f}秒；原因：{d.get('error','有效模型决策')}。")
        for e in r['events']:
            if e['timing_id'] not in PUBLIC_EVENTS:continue
            if e['timing_id']=='cards_drawn':lines.append(f"   {e['actor']} {names[e['actor']]}摸{len(e['card_uids'])}张："+'、'.join(card_label(cards[u]) for u in e['card_uids']))
            else:lines.append('   结算：'+json.dumps(public_events([e])[0],ensure_ascii=False))
        lines.append('   体力：'+'；'.join(f"{p} {names[p]} {v['hp']}/{v['max_hp']}"+('（阵亡）' if not v['alive'] else '') for p,v in r['players_after'].items()))
        lines.append('')
    lines += ['## 当前结果','',('获胜：'+ '、'.join(p+' '+names[p] for p in winning) if winning else f'尚未结束；状态 {sim.status}；停止原因 {error or "正在进行"}。'),
              f'已进行{turns}个正常回合、{len(actions)}项选择、{sum(p.provider.calls for p in policies.values())}次实际API调用。',
              '实体守恒：160/160；这是一局测试，不证明普遍最优胜率。']
    md_path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
def record_transition(before,event_cursor,actor):
    events=sim.events[event_cursor:];history.extend(public_events(events))
    for p in policies.values():p.record_settled_transition(before,public_snapshot(sim.state),sim.state['teams'],events,actor)
def choose(actor,candidates):
    p=policies[actor]
    if len(candidates)>1 and sum(p.provider.calls for p in policies.values())>=args.max_calls:raise AIError('global_api_call_budget_exhausted')
    # Share only same-team actionable intentions, never full private audits or secret options.
    team=next(t for t in sim.state['teams'] if actor in t)
    if sim.state['response_window'].get('skill_choice')!='draft_mouyi_target':
        for ally in team:
            if ally!=actor and ally in policies[ally].intent:p.intent[ally]=policies[ally].intent[ally]
    print(json.dumps({'turn':turns,'actor':actor,'choices':len(candidates),'phase':sim.state['current_phase'],'window':sim.state['response_window'].get('skill_choice')},ensure_ascii=True),flush=True)
    return p.choose(sim.state,actor,candidates,history)

save()
try:
    while step<args.max_turns and sim.status!='game_over':
        if sim.status=='await_draw':
            if not sim.state['discard']:error='牌堆不足且弃牌堆为空';break
            shuffle_count+=1;sim.reshuffle_discard(args.seed+shuffle_count);save();continue
        if sim.status=='need_info':error='缺少结算事实：'+str(sim.missing_fields);break
        pid=list(names)[step%4]
        if stage=='begin':
            if not sim.state['players'][pid]['alive']:step+=1;continue
            turns+=1;sim.state['round_id']=step//4+1
            sim.begin_turn(pid,f'turn-{turns}',first_normal_turn=pid not in seen);seen.append(pid) if pid not in seen else None
            stage='play';discard_selected=[];save();continue
        window=sim.state['response_window']
        if not sim.state['players'][pid]['alive'] and not window['active'] and not sim.stack:
            step+=1;stage='begin';discard_selected=[];save();continue
        if window['active'] or (stage=='play' and sim.state['current_phase']=='play'):
            actor=window['actor'] if window['active'] else pid
            candidates=sim.legal_actions(actor)
            if not candidates:raise AIError('unexpected_no_legal_actions')
            before=public_snapshot(sim.state);cursor=len(sim.events)
            action,decision=choose(actor,candidates);sim.apply(action)
            record_transition(before,cursor,actor)
            actions.append({'turn':turns,'action':action,'decision':decision,'events':deepcopy(sim.events[cursor:]),
                            'players_after':deepcopy(sim.state['players']),
                            'settled_reward':settled_reward(before,public_snapshot(sim.state),next(t for t in sim.state['teams'] if actor in t),sim.events[cursor:])})
            if action['type']=='end_play_phase':stage='discard'
            save()
            print(json.dumps({'played':actor,'action':action.get('effective_card_name') or action.get('option') or action['type'],
                              'hp':{p:v['hp'] for p,v in sim.state['players'].items()}},ensure_ascii=True),flush=True)
            continue
        if sim.status=='phase_finished':stage='discard'
        if stage=='discard':
            hand=sim.state['hands'][pid];needed=max(0,len(hand)-max(0,sim.state['players'][pid]['hp']))
            remaining=needed-len(discard_selected)
            if remaining:
                resources=[c for c in hand if c['uid'] not in discard_selected]
                amount=remaining if comb(len(resources),remaining)<=256 else 1
                candidates=[{'candidate_id':f'D{i:03d}','type':'choose_cards','actor':pid,'targets':[],
                             'subcards':[c['uid'] for c in subset],
                             'context':{'operation':'discard_card','required_count':needed,'selected_cards':list(discard_selected),'remaining_count':remaining}}
                            for i,subset in enumerate(combinations(resources,amount))]
                action,decision=choose(pid,candidates);discard_selected.extend(action['subcards'])
                actions.append({'turn':turns,'action':action,'decision':decision,'events':[], 'players_after':deepcopy(sim.state['players'])});save();continue
            before=public_snapshot(sim.state);cursor=len(sim.events);stage='finish';sim.finish_turn(discard_selected)
            record_transition(before,cursor,pid)
            if actions:actions[-1]['events'].extend(deepcopy(sim.events[cursor:]));actions[-1]['players_after']=deepcopy(sim.state['players'])
            save();continue
        if stage=='finish' and sim.status=='ready':step+=1;stage='begin';save();continue
        raise AIError('unexpected_match_stage')
    if sim.status!='game_over' and error is None:error='正常回合预算耗尽'
except AIError as exc:error=str(exc)
finally:save()
print(json.dumps({'status':sim.status,'error':error,'turns':turns,'actions':len(actions),'calls':sum(p.provider.calls for p in policies.values())},ensure_ascii=True),flush=True)
