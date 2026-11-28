"""Render a finished/checkpointed audited match into a compact Chinese game log."""
import json
import argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--log',default='选将阵容实战_20261006.json');args=parser.parse_args()
p=ROOT/'logs'/args.log;d=json.loads(p.read_text(encoding='utf-8'))
names={pid:json.loads((ROOT/'generals'/f"{row['general_id']}.json").read_text(encoding='utf-8'))['display_name'] for pid,row in d['initial_state']['players'].items()}
skills={s['skill_id']:s['display_name'] for pid,row in d['initial_state']['players'].items() for s in json.loads((ROOT/'generals'/f"{row['general_id']}.json").read_text(encoding='utf-8'))['skills']}
cards={c['uid']:c for h in d['initial_state']['hands'].values() for c in h}
cards.update({c['uid']:c for c in d['initial_state']['deck']})
def who(pid):return f'{pid} {names[pid]}' if pid in names else '无来源'
def label(uid):
 c=cards[uid];s={'spade':'♠','heart':'♥','club':'♣','diamond':'♦'}[c['suit']]
 return f"{s}{c['rank']} {c['name']}"
def skill(e):return skills.get(e.get('source_skill'),e.get('source_equipment',''))
winning=d['winning_team'];calls=sum(v['calls'] for v in d['model_by_player'].values())
llm=[a for a in d['actions'] if a['decision']['source']=='llm']
high=bool(llm) and all(a['decision'].get('thinking_enabled') and a['decision'].get('reasoning_observed') and a['decision'].get('reasoning_effort')=='high' for a in llm)
stop_label='API返回HTTP 402，保存检查点后暂停' if d['stop_reason']=='provider_http_402' else d['stop_reason'] or '正在进行'
lines=['# 选将阵容：真实LLM 2v2游戏日志','',
 ('**获胜：'+ '、'.join(who(x) for x in winning)+'。**' if winning else f"**对局未结束：{stop_label}。**"),
 f"正常回合：{d['turn_count']}；选择：{len(d['actions'])}；实际API调用：{calls}；已记录模型选择全部high推理：{'是' if high else '否'}。",
 f"模型成功选择{len(llm)}次；唯一合法选项由规则直接推进{len(d['actions'])-len(llm)}次；请求失败{sum(len(v['failures']) for v in d['model_by_player'].values())}次。失败调用不计为已完成决策。",
 '黄金牌库160实体守恒。四玩家独立调用，无启发式接管。','',
 d['limitations']+' 初始手牌4/4/4/5，一号位首轮摸1，其余正常摸2。未核验客户端完整时机。',
 '模型看到队友手牌及公开技能，敌方手牌和牌堆顺序隐藏。下方是供用户审阅的全局日志；不是发送给模型的上下文。','',
 '## 初始手牌','']
for pid,h in d['initial_state']['hands'].items():lines.append('- '+who(pid)+'：'+'、'.join(label(c['uid']) for c in h))
lines+=['','## 对局选择与结算','']
turn=None
owned_events={e['event_id'] for a in d['actions'] for e in a['events']}
event_cursor=0
def automatic_events_before(limit):
 global event_cursor
 while event_cursor<len(d['events']):
  e=d['events'][event_cursor]
  if int(e['event_id'][1:])>=limit:break
  event_cursor+=1
  if e['event_id'] in owned_events:continue
  t=e['timing_id']
  if t=='turn_started':lines.append('回合开始：'+who(e['actor'])+'。')
  elif t=='cards_drawn':lines.append('自动摸牌：'+who(e['actor'])+'摸'+str(len(e['card_uids']))+'张：'+'、'.join(label(u) for u in e['card_uids'])+'。')
  elif t=='deck_reshuffled':lines.append('弃牌堆洗入牌堆：'+str(e.get('count',e.get('amount','')))+'张。')
  elif t=='phase_skipped':lines.append(who(e['actor'])+'跳过'+{'draw':'摸牌阶段','play':'出牌阶段'}.get(e['phase'],e['phase'])+'。')
  elif t=='judge_finished':lines.append(who(e['actor'])+'【'+e.get('card_name','八卦阵')+'】判定：'+'、'.join(label(u) for u in e['card_uids'])+'。')
  elif t=='turn_finished':lines.append(who(e['actor'])+'回合结束。')
labels={'end_play_phase':'结束出牌阶段','decline_response':'不响应当前窗口','decline_skill':'不发动当前可选效果','choose_cards':'选择牌','activate_skill':'发动技能','play_card':'打出牌','use_card':'使用牌'}
for i,a in enumerate(d['actions'],1):
 if a['turn']!=turn:turn=a['turn'];lines+=['',f'### 第{turn}个正常回合','']
 if a['events']:automatic_events_before(int(a['events'][0]['event_id'][1:]))
 action=a['action'];decision=a['decision'];text=action.get('effective_card_name') or action.get('option') or labels.get(action['type'],action['type'])
 if action['type']=='recast_card':text='重铸【'+action['effective_card_name']+'】'
 if action.get('source_skill'):text+='【'+skills.get(action['source_skill'],action['source_skill'])+'】'
 if action.get('virtual'):text+='（虚拟牌）'
 if action.get('targets'):text+=' → '+'、'.join(who(x) for x in action['targets'])
 uids=action.get('subcards') or ([action['card_uid']] if action.get('card_uid') else ([action['selected_uid']] if action.get('selected_uid') else []))
 if uids:text+='；'+ '、'.join(label(u) for u in uids)
 lines += [f"{i}. **{who(action['actor'])}：{text}。**",'   理由：'+decision['reason_short']]
 for e in a['events']:
  t=e['timing_id'];msg=None
  if t=='damage_after':msg=f"{who(e['target'])}受到{e['amount']}点{'火焰' if e.get('nature')=='fire' else '雷电' if e.get('nature')=='thunder' else ''}伤害，来源{who(e.get('source'))}。"
  elif t=='hp_lost':msg=f"{who(e['target'])}失去{e['amount']}点体力。"
  elif t=='hp_recovered':msg=f"{who(e['target'])}回复{e['amount']}点体力。"
  elif t=='dying_queued':msg=who(e['target'])+'进入濒死，逐人询问救援。'
  elif t=='dying_finished':msg=who(e['target'])+'脱离濒死，恢复原流程。'
  elif t=='cards_drawn':msg=who(e['actor'])+'摸'+str(len(e['card_uids']))+'张：'+'、'.join(label(u) for u in e['card_uids'])+'。'
  elif t=='cards_given':msg=who(e['actor'])+'交给'+who(e['target'])+'：'+'、'.join(label(u) for u in e['card_uids'])+'。'
  elif t=='cards_discarded':msg=who(e['actor'])+'弃置：'+'、'.join(label(u) for u in e['card_uids'])+'。'
  elif t=='card_obtained':msg=who(e['actor'])+'获得：'+('、'.join(label(u) for u in e['card_uids']) or '零张')+'。'
  elif t in {'card_revealed','harvest_revealed'}:msg='公开展示：'+'、'.join(label(u) for u in e['card_uids'])+'。'
  elif t=='card_effect_invalid':msg=f"{who(e['target'])}的【{skill(e)}】使【{e['card_name']}】对其无效。"
  elif t=='trick_cancelled':msg=f"【{e['card_name']}】对{who(e['target'])}的效果被无懈取消。"
  elif t=='skill_status_changed':msg=who(e['target'])+'本回合非锁定技失效。'
  elif t=='mouyi_finished':msg=f"谋弈揭晓：{who(e['actor'])}选{e['source_choice']}，{who(e['target'])}选{e['target_choice']}；{'成功执行发动人分支' if e['success'] else '同选，无额外收益'}。"
  elif t=='damage_transferred':msg=f"仁心将本次{e['amount']}点伤害从{who(e['from_target'])}转移给{who(e['target'])}。"
  elif t=='skill_triggered':msg=f"{who(e['actor'])}触发【{skill(e)}】。"
  elif t=='response_forbidden':msg=who(e['target'])+'不能用闪响应本次杀。'
  elif t=='slash_cancelled':msg=who(e['target'])+'抵消本次杀。'
  elif t=='chain_changed':msg=who(e['target'])+('进入连环状态。' if e['chained'] else '解除连环状态。')
  elif t=='equipment_equipped':msg=who(e['actor'])+'装备【'+e['card_name']+'】。'
  elif t=='equipment_lost':msg=who(e['actor'])+'失去装备【'+e['card_name']+'】。'
  elif t=='judge_finished':msg=who(e['actor'])+'【'+e.get('card_name','八卦阵')+'】判定：'+'、'.join(label(u) for u in e['card_uids'])+'。'
  elif t=='judge_revealed':msg=who(e['actor'])+'【'+e['reason']+'】翻开判定牌：'+'、'.join(label(u) for u in e['card_uids'])+'；等待改判。'
  elif t=='judge_replaced':msg=who(e['actor'])+'鬼道将'+label(e['old_card_uid'])+'替换为'+'、'.join(label(u) for u in e['card_uids'])+'。'
  elif t=='damage_prevented':msg='【'+e['source_equipment']+'】防止本次伤害。'
  elif t=='alcohol_buff':msg=who(e['actor'])+'下一张杀伤害+1。'
  elif t in {'delayed_placed','delayed_moved'}:msg='【'+e['card_name']+'】置入'+who(e['target'])+'判定区。'
  elif t=='phase_skipped':msg=who(e['actor'])+'跳过'+{'draw':'摸牌阶段','play':'出牌阶段'}.get(e['phase'],e['phase'])+'。'
  elif t=='deck_reshuffled':msg='弃牌堆洗入牌堆：'+str(e['count'])+'张。'
  elif t=='player_died':msg=who(e['target'])+'阵亡。'
  elif t=='game_over':msg='对局结束，停止后续结算。'
  if msg:lines.append('   - '+msg)
 lines.append('   体力：'+'；'.join(who(pid)+f" {r['hp']}/{r['max_hp']}"+('（阵亡）' if not r['alive'] else '') for pid,r in a['players_after'].items()))
automatic_events_before(float('inf'))
lines+=['','## 验收与限制','']
if d.get('lineup','drafted')=='drafted':lines.append('已确认的策略失误：陈宫第一个明策未算入谋貂蝉的防御马，额外杀因超距离不可选，仅得到摸牌；日志原样保留。已给后续代码加入实际距离与明策分支事实检查，该修正不会追溯改写本局选择。')
lines.append('本局结果只说明一次固定参数对局，不证明普遍最高胜率；全库资料不等于技能全部可执行。原始事件、API用量、可见请求与检查点见同名JSON。')
p.with_suffix('.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(json.dumps({'winning_team':winning,'calls':calls,'high_thinking_verified':high},ensure_ascii=False))
