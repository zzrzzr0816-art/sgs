"""Deterministic restricted match; produces readable logs from actual simulator events."""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import random
from .card_pool import CardPool
from .engine import evaluate_action
from .resolution import ResolutionSimulator
from .reward import public_snapshot,settled_reward,reward_contract

ROOT=Path(__file__).resolve().parents[1]
NAMES={'P1':'孙权','P2':'张飞','P3':'黄盖','P4':'黄忠'}
GENERALS={'P1':'sun_quan','P2':'zhang_fei','P3':'huang_gai','P4':'huang_zhong'}
SKILLS={'standard.sun_quan.skill_1':'制衡','standard.huang_gai.skill_1':'苦肉','standard.zhang_fei.skill_2':'蛇矛'}
SUITS={'spade':'♠','heart':'♥','club':'♣','diamond':'♦'}

def initial_state(seed):
    pool=CardPool.load(ROOT/'cards/golden_2v2.json')
    deck=[{'uid':c['catalog_copy_id'],'name':c['printed_name'],'suit':c['printed_suit'],'rank':c['printed_rank']}
          for c in pool.catalog['copies']]
    random.Random(seed).shuffle(deck)
    hands={}
    for pid in NAMES:
        count=5 if pid=='P4' else 4
        hands[pid]=deck[:count];del deck[:count]
    players={pid:{'alive':True,'hp':4,'max_hp':4,'initial_position':int(pid[1]),'equipment':[],'judgment':[],
                  'general_id':'standard.'+GENERALS[pid],'skill_state':'user_text_enabled',
                  'skill_revision':'user_text_20261005','gender':'male'} for pid in NAMES}
    return {'players':players,'hands':hands,'deck':deck,'discard':[],
            'seat_order':list(NAMES),'teams':[['P1','P4'],['P2','P3']],
            'current_player':'P1','current_phase':'play','phase_id':'initial',
            'skill_counters':{'zhiheng':0,'shemao':0},'slash_used':0,'response_window':{'active':False},
            'rescue_order':list(NAMES),'fixture_only':True,'random_seed':seed}

def card_label(c):
    rank={1:'A',11:'J',12:'Q',13:'K'}.get(c['rank'],str(c['rank']))
    return SUITS[c['suit']]+rank+' '+c['name']

def run_match(seed=20261005,max_turns=80,policy=None,ai_players=("P1","P2","P3","P4"),strict_ai=True,progress=None):
    initial=initial_state(seed);sim=ResolutionSimulator(initial)
    initial_public=public_snapshot(sim.state)
    if policy:
        policy.intent.clear();policy.reward_feedback.clear()
    lookup={c['uid']:c for h in initial['hands'].values() for c in h}
    lookup.update({c['uid']:c for c in initial['deck']})
    lines=['# 四武将离线模拟游戏日志','',f'随机种子：{seed}。牌池：黄金牌库160张；初始位置1/4对2/3。',
           '四名武将体力上限统一设为4，这是测试参数；救援顺序固定P1→P2→P3→P4，也是模拟参数。',
           '黄金牌库15种锦囊与22种装备已启用；四武将技能采用提供文本。',
           ('模型控制：'+','.join(ai_players)+'；其余玩家用基础评分器。' if policy else '双方使用基础评分器。')+'铁索重铸/连环与增伤酒已启用。','',
           '## 初始状态','']
    for pid in NAMES:lines.append(f"- {pid} {NAMES[pid]}：4/4体力；手牌："+'、'.join(card_label(c) for c in initial['hands'][pid]))
    lines+=['','## 对局过程','']
    cursor=0;actions=[];seen_turns=set();stopped=None;turns=0;public_history=[]
    from .model_policy import AIError,AIBudgetExhausted
    def drain():
        nonlocal cursor
        for e in sim.events[cursor:]:
            who=lambda pid:f'{pid} {NAMES[pid]}'
            t=e['timing_id']
            if t in {'turn_started','card_using','card_recast','cards_drawn','cards_discarded','damage_after','hp_lost',
                     'hp_recovered','chain_changed','player_died','response_forbidden','game_over','equipment_equipped','equipment_lost','judge_finished',
                     'card_revealed','harvest_revealed','card_played','card_obtained','delayed_placed','delayed_moved','phase_skipped','nullification_changed','trick_cancelled'}:
                public={k:deepcopy(e[k]) for k in ('timing_id','actor','source','target','card_name','amount','chained','phase','cancelled','source_equipment') if k in e}
                if t=='cards_drawn':public['count']=len(e['card_uids'])
                elif e.get('hidden_transfer'):public['count']=len(e['card_uids'])
                elif 'card_uids' in e:public['revealed_cards']=[card_label(lookup[uid]) for uid in e['card_uids']]
                public_history.append(public)
            if t=='turn_started':lines.append(f"\n### {e['turn_id']}：{who(e['actor'])}\n")
            elif t=='cards_drawn':lines.append(f"- {who(e['actor'])}摸{len(e['card_uids'])}张："+'、'.join(card_label(lookup[uid]) for uid in e['card_uids']))
            elif t in {'damage_after','hp_lost'}:
                hp=sim.state['players'][e['target']]['hp']
                source=who(e['source']) if e.get('source') else '无来源'
                lines.append(f"- {who(e['target'])}"+(f"受到{source}造成的{e['amount']}点伤害" if t=='damage_after' else f"失去{e['amount']}点体力")+f"。")
            elif t=='hp_recovered':lines.append(f"- {who(e['target'])}回复{e['amount']}点体力。")
            elif t=='dying_queued':lines.append(f"- {who(e['target'])}进入濒死，暂停父流程并逐人求救。")
            elif t=='dying_finished':lines.append(f"- {who(e['target'])}脱离濒死，恢复父流程。")
            elif t=='response_forbidden':lines.append(f"- 烈弓条件成立，{who(e['target'])}不能使用闪。")
            elif t=='slash_cancelled':lines.append(f"- {who(e['target'])}的闪抵消本次杀。")
            elif t=='player_died':lines.append(f"- **{who(e['target'])}阵亡。**")
            elif t=='cards_discarded' and e.get('reason')=='hand_limit':
                lines.append(f"- {who(e['actor'])}弃牌阶段弃置："+'、'.join(card_label(lookup[uid]) for uid in e['card_uids']))
            elif t=='chain_changed':lines.append(f"- {who(e['target'])}"+('进入连环状态。' if e['chained'] else '解除连环状态。'))
            elif t=='alcohol_buff':lines.append(f"- {who(e['actor'])}获得本回合下一张杀伤害+1效果。")
            elif t=='equipment_equipped':lines.append(f"- {who(e['actor'])}装备【{e['card_name']}】。")
            elif t=='equipment_lost':lines.append(f"- {who(e['actor'])}失去装备【{e['card_name']}】。")
            elif t=='judge_finished':lines.append(f"- {who(e['actor'])}【{e.get('card_name','八卦阵')}】判定："+'、'.join(card_label(lookup[uid]) for uid in e['card_uids']))
            elif t=='card_played':lines.append(f"- {who(e['actor'])}打出"+'、'.join(card_label(lookup[uid]) for uid in e['card_uids']))
            elif t in {'card_revealed','harvest_revealed'}:lines.append('- 公开展示：'+'、'.join(card_label(lookup[uid]) for uid in e['card_uids']))
            elif t=='card_obtained':lines.append(f"- {who(e['actor'])}获得："+'、'.join(card_label(lookup[uid]) for uid in e['card_uids']))
            elif t in {'delayed_placed','delayed_moved'}:lines.append(f"- 【{e['card_name']}】置入{who(e['target'])}判定区。")
            elif t=='phase_skipped':lines.append(f"- {who(e['actor'])}跳过"+{'draw':'摸牌阶段','play':'出牌阶段'}[e['phase']]+'。')
            elif t=='trick_cancelled':lines.append(f"- 无懈链抵消【{e['card_name']}】对{who(e['target'])}的效果。")
            elif t=='card_effect_invalid':lines.append(f"- {who(e['target'])}的【{e['source_equipment']}】令【{e.get('card_name','杀')}】无效。")
            elif t=='damage_prevented':lines.append(f"- 【{e['source_equipment']}】防止本次伤害。")
            elif t=='game_over':lines.append('- **对局结束；停止后续摸牌和行动。**')
        cursor=len(sim.events)
    def finish_actor_turn(actor):
        hand=sim.state['hands'][actor]
        # Basic retained-resource values; never select enemy hidden card UIDs.
        value={'桃':4,'闪':3,'杀':2,'火杀':2,'雷杀':2,'酒':1}
        number=max(0,len(hand)-max(0,sim.state['players'][actor]['hp']))
        discard=sorted(hand,key=lambda c:(value.get(c['name'],0),c['uid']))[:number]
        discard_uids=[c['uid'] for c in discard]
        if policy and actor in ai_players and number:
            from itertools import combinations
            from math import comb
            staged=comb(len(hand),number)>256
            subsets=list(combinations(hand,1 if staged else number))
            discard_choices=[{'candidate_id':f'D{i:03d}','type':'choose_cards','actor':actor,'targets':[],
                              'subcards':[c['uid'] for c in subset],'context':{'operation':'discard_card','required_count':number}}
                             for i,subset in enumerate(subsets)]
            try:
                discard_uids=[]
                for selection in range(number if staged else 1):
                    current=[a for a in discard_choices if not any(uid in discard_uids for uid in a['subcards'])]
                    for a in current:
                        a['context'].update(selected_cards=list(discard_uids),remaining_count=number-len(discard_uids))
                    discard_action,discard_decision=policy.choose(sim.state,actor,current,public_history)
                    discard_uids.extend(discard_action['subcards'])
                    actions.append({'turn':turns,'action':discard_action,'decision':discard_decision})
                    if discard_decision['source']=='llm':lines.append('- AI弃牌理由：'+discard_decision['reason_short'])
            except AIBudgetExhausted:raise
            except AIError as error:
                if strict_ai:raise
                lines.append('- 弃牌决策回退基础评分器：'+str(error))
        sim.finish_turn(discard_uids);drain()
    for step in range(max_turns):
        pid=list(NAMES)[step%4]
        if not sim.state['players'][pid]['alive']:continue
        turns+=1
        sim.begin_turn(pid,f'第{turns}回合',first_normal_turn=pid not in seen_turns);seen_turns.add(pid);drain()
        for operation in range(100):
            if sim.status in {'game_over','await_draw','need_info'}:break
            w=sim.state['response_window'];actor=w['actor'] if w['active'] else pid
            try:choices=sim.legal_actions(actor)
            except ValueError as error:stopped='unsupported_context: '+str(error);break
            if not choices:break
            view=sim.view(actor)
            # Rescue only one's own team, using the same resource scoring as the advisor.
            decision={'source':'heuristic','reason_short':'基础评分器选择。'}
            if policy and actor in ai_players:
                try:
                    chosen,decision=policy.choose(sim.state,actor,choices,public_history)
                except AIBudgetExhausted as error:
                    stopped=str(error);break
                except AIError as error:
                    if strict_ai:stopped=str(error);break
                    chosen=max(choices,key=lambda a:(evaluate_action(a,view,actor),a['candidate_id']))
                    decision={'source':'fallback','reason_short':'模型异常，回退基础评分器。','error':str(error)}
            else:chosen=max(choices,key=lambda a:(evaluate_action(a,view,actor),a['candidate_id']))
            if progress:progress({'turn':turns,'actor':actor,'source':decision['source'], 'reason_short':decision['reason_short']})
            targets='、'.join(f'{p} {NAMES[p]}' for p in chosen['targets'])
            if chosen['type']=='end_play_phase':text=f'{actor} {NAMES[actor]}结束出牌阶段。'
            elif chosen['type']=='decline_response':text=f'{actor} {NAMES[actor]}放弃'+('救援。' if w.get('kind')=='rescue' else f"本次{w.get('card_name','牌')}响应。")
            elif chosen['type']=='decline_skill':text=f'{actor} {NAMES[actor]}不发动当前技能/装备效果。'
            elif chosen['type'] in {'activate_equipment','choose_cards','choose_option'}:
                text=f"{actor} {NAMES[actor]}选择{chosen.get('source_equipment',chosen.get('source_skill',w.get('trick_name','当前选项')))}：{chosen.get('option',chosen.get('selection_operation',chosen['type']))}"
                if chosen.get('subcards'):text+='，选牌：'+'、'.join(card_label(lookup[uid]) for uid in chosen['subcards'])
                if chosen.get('selected_uid'):text+='，牌：'+card_label(lookup[chosen['selected_uid']])
                if chosen.get('random_hidden_hand'):text+='，选择目标的一张随机手牌（不指定隐藏UID）'
                text+='。'
            elif chosen['type']=='recast_card':text=f"{actor} {NAMES[actor]}重铸{card_label(lookup[chosen['card_uid']])}。"
            elif chosen.get('source_skill'):
                skill=SKILLS[chosen['source_skill']]
                cost='、'.join(card_label(lookup[uid]) for uid in chosen.get('subcards',[]))
                text=f'{actor} {NAMES[actor]}发动【{skill}】'+(f'，消耗{cost}' if cost else '')+(f'，对{targets}使用虚拟杀' if targets else '')+'。'
            elif chosen.get('virtual'):
                text=f"{actor} {NAMES[actor]}通过【{chosen['source_equipment']}】以"+'、'.join(card_label(lookup[uid]) for uid in chosen['subcards'])+f"作为{chosen['effective_card_name']}使用/打出，目标{targets}。"
            else:
                text=f"{actor} {NAMES[actor]}使用{card_label(lookup[chosen['card_uid']])}"+(f'，目标{targets}' if targets else '，响应当前窗口')+'。'
            lines.append('- '+text)
            if decision.get('planning_summary'):
                for analysis in decision['planning_summary'].get('matchup_analysis',[]):
                    lines.append(f"  技能局势分析 {analysis['player']}：{analysis['threat_or_synergy']} 应对/配合：{analysis['response_plan']}")
                lines.append('  模型方案比较：')
                for route in decision['planning_summary']['routes']:
                    lines.append(f"  - {route['first_candidate_id']}：{route['plan']} 收益：{route['gain']} 风险：{route['risk']} 重规划条件：{route['replan_when']}")
            if decision['source'] in {'llm','fallback'}:lines.append(f"  决策来源：{decision['source']}；理由：{decision['reason_short']}")
            actions.append({'turn':turns,'action':deepcopy(chosen),'score':evaluate_action(chosen,view,actor),'decision':deepcopy(decision)})
            before_reward=public_snapshot(sim.state);event_start=len(sim.events)
            sim.apply(chosen);drain()
            actor_team=next(t for t in sim.state['teams'] if actor in t)
            settled=settled_reward(before_reward,public_snapshot(sim.state),actor_team,sim.events[event_start:])
            actions[-1]['settled_reward']=settled
            if policy:policy.record_settled_transition(before_reward,public_snapshot(sim.state),sim.state['teams'],sim.events[event_start:],actor)
            if settled['enemy_eliminated'] or settled['our_eliminated'] or settled['outcome']!='ongoing':
                lines.append(f"  已结算团队结果：{settled['outcome']}；敌方减员{settled['enemy_eliminated']}；我方减员{settled['our_eliminated']}；终局奖励{settled['terminal_reward']}。")
            lines.append('- 当前体力：'+'；'.join(f"{p} {NAMES[p]} {v['hp']}/4"+('（阵亡）' if not v['alive'] else '') for p,v in sim.state['players'].items()))
            if chosen['type']=='end_play_phase':break
        else:stopped='单回合超过100动作预算'
        if sim.status=='phase_finished' and not stopped:
            try:finish_actor_turn(pid)
            except AIError as error:stopped=str(error)
        if sim.status in {'game_over','await_draw','need_info'} or stopped:break
    if sim.status != 'game_over' and stopped is None and step == max_turns-1:
        stopped='normal_turn_budget_exhausted'
    winning=None
    if sim.status=='game_over':
        winning=next(team for team in sim.state['teams'] if any(sim.state['players'][p]['alive'] for p in team))
        summary='获胜队伍：'+'、'.join(f'{p} {NAMES[p]}' for p in winning)
    else:summary=f'模拟停止：{stopped or sim.status}，{sim.missing_fields}；不报告获胜。'
    lines+=['','## 结果','',summary,f'共{turns}个正常回合、{len(actions)}个动作、{len(sim.events)}条底层事件。',
            '这是限定规则范围的一次固定种子模拟；不证明实战胜率或全规则覆盖。']
    # Verify conservation of the real 160 catalog copies, including terminal processing cards.
    remaining=[c['uid'] for zone in ('deck','discard','processing') for c in sim.state[zone]]
    remaining += [c['uid'] for hand in sim.state['hands'].values() for c in hand]
    remaining += [c['uid'] for p in sim.state['players'].values() for zone in ('equipment','judgment') for c in p[zone]]
    remaining += [c['uid'] for c in sim.state.get('harvest_pool',[])]
    if len(remaining)!=160 or len(set(remaining))!=160:raise AssertionError('牌实体守恒失败')
    return {'seed':seed,'simulation_only':True,'initial_state':initial,'final_state':sim.state,'status':sim.status,
            'reward_objective':reward_contract(),'team_rewards':[{'team':team,'result':settled_reward(initial_public,public_snapshot(sim.state),team,sim.events)} for team in sim.state['teams']],
            'winning_team':winning,'turn_count':turns,'actions':actions,'events':sim.events,'stop_reason':stopped,
            'ai_players':list(ai_players) if policy else [],'model_requests':policy.provider.calls if policy else 0,
            'model_audit':deepcopy(policy.audit) if policy else [],
            'model_usage':deepcopy(policy.provider.total_usage) if policy else {},
            'model_failures':deepcopy(policy.provider.failures) if policy else []},'\n'.join(lines)+'\n'

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--seed',type=int,default=20261005)
    mode=parser.add_mutually_exclusive_group();mode.add_argument('--ai',action='store_true',default=True);mode.add_argument('--heuristic',action='store_false',dest='ai')
    parser.add_argument('--ai-player',action='append',choices=list(NAMES));parser.add_argument('--max-calls',type=int,default=200);parser.add_argument('--strict-ai',action='store_true',default=True);parser.add_argument('--progress',action='store_true')
    parser.add_argument('--output',default=str(ROOT/'logs/模拟对局_20261005'));args=parser.parse_args()
    policy=None
    if args.ai:
        from .model_policy import AIConfig,ChatProvider,ModelPolicy,AIError
        from .rules import RuleLibrary
        try:policy=ModelPolicy(ChatProvider(AIConfig.from_env(max_calls=args.max_calls)),RuleLibrary(ROOT/'generals'))
        except AIError as error:parser.error(str(error))
    progress=(lambda row:print(json.dumps(row,ensure_ascii=True),flush=True)) if args.progress else None
    report,text=run_match(args.seed,policy=policy,ai_players=tuple(args.ai_player or list(NAMES)),strict_ai=args.strict_ai,progress=progress)
    path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True)
    path.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    path.with_suffix('.md').write_text(text,encoding='utf-8')
    print(json.dumps({'status':report['status'],'winner':report['winning_team'],'turns':report['turn_count'],
        'actions':len(report['actions']),'model_requests':report['model_requests'],'stop_reason':report['stop_reason'],'log':str(path.with_suffix('.md'))},ensure_ascii=True))

if __name__=='__main__':main()
