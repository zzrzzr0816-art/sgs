"""Deterministic external action driver; all rule resolution stays in GameWorld."""
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model import GameWorld,RuleError


def run(seed=17):
    ids=['标/虎/张飞','标/虎/赵云','标/主/孙权','标/主/刘备']
    w=GameWorld(ids,seed=seed)
    lines=['# 标包世界闭环示例对局', '',
           f'随机种子：{seed}。正式运行模型、卡牌规则均启用。',
           '阵容：P1张飞＋P4刘备，对阵P2赵云＋P3孙权。',
           '独立测试驱动推进六个阶段，选择杀、桃、酒与仁德；其余牌可留存或弃置。',
           '这是简单固定行动规则的模拟，不是训练后的AI，也不覆盖全部卡牌与技能。',
           '日志包含全部手牌，仅用于开发回放。','']
    actions=[]
    def label(uid):
        c=w.cards[uid]
        return f'{c.printed_name}[{c.printed_suit}/{c.printed_rank}/{uid}]'
    def cmd(op,description,**args):
        before=len(w.events)
        result=w.command(op,**args)
        events=w.events[before:]
        actions.append({'number':len(actions)+1,'description':description,'command':w.commands[-1],
                        'event_ids':[e.event_id for e in events]})
        lines.append(f'{len(actions)}. {description}')
        for e in events:
            if e.event_type=='CARD_USE' and e.payload.get('usage_rule'):
                rule=e.payload['usage_rule']
                if rule['modifiers']:
                    lines.append('   - 杀次数规则来源：'+json.dumps(rule['modifiers'],ensure_ascii=False))
            if e.event_type=='HP_CHANGE': lines.append(f'   - 体力变化 {e.target}：{json.dumps(e.payload,ensure_ascii=False)}')
            if e.event_type=='DEATH': lines.append(f'   - {e.target}死亡')
            if 'DYING_ENTER' in e.payload.get('timings',[]): lines.append(f'   - {e.target}进入濒死')
            if e.event_type=='DRAW': lines.append(f'   - {e.target}摸牌：{e.payload.get("count")}张')
        return result
    def hand(pid,name):
        return [c for c in w.cards_in(pid,'手牌') if w.effective(c,'name',pid)==name]
    def settle():
        for _ in range(100):
            if w.match_state['ended']: return
            if w.resolution_stack:
                target=w.resolution_stack[-1]['dying']
                rescued=False
                for actor in [target]+[p for p in w.players if p!=target]:
                    if not w.players[actor].alive or w.players[actor].team!=w.players[target].team: continue
                    cards=hand(actor,'桃') or (hand(actor,'酒') if actor==target else [])
                    if cards:
                        cmd('rescue',f'{actor}用{label(cards[0])}救援{target}',actor=actor,target=target,uid=cards[0])
                        rescued=True; break
                if not rescued: cmd('resolve_dying',f'{target}无可用救援，结束求桃',player=target,rescue_exhausted=True)
                continue
            window=next((r for r in reversed(w.response_windows) if r.result is None),None)
            if window:
                cards=hand(window.responder,window.requested_response)
                uid=cards[0] if cards else None
                # Zhao Yun's conversion is offered through the common skill entry.
                if not uid and w.players[window.responder].character.template_id=='标/虎/赵云' and window.requested_response=='闪' and hand(window.responder,'杀'):
                    uid=hand(window.responder,'杀')[0]
                    cmd('use_skill_card',f'{window.responder}发动龙胆，以{label(uid)}转化闪',player=window.responder,skill='龙胆',cards=[uid],window_id=window.window_id)
                else:
                    cmd('respond',f'{window.responder}响应{window.requested_response}：'+(label(uid) if uid else '放弃'),window_id=window.window_id,uid=uid)
                continue
            if w.pending_uses:
                use_id=next(iter(w.pending_uses))
                cmd('resume_use',f'继续结算{use_id}',use_id=use_id); continue
            if w.pending_chains:
                cmd('resume_chain','继续属性传导'); continue
            return
        raise RuntimeError('Unsettled resolution')
    cmd('start_match','开始对局，洗牌并分发开局手牌')
    for pid in w.players: lines.append(f'   - {pid}开局手牌：'+ '、'.join(label(c) for c in w.cards_in(pid,'手牌')))
    for turn in range(1,301):
        pid=w.seat_order[(turn-1)%4]
        if not w.players[pid].alive: continue
        cmd('start_turn',f'第{w.turn_state["number"]+1}回合，{pid}',player=pid)
        for phase in w.PHASES:
            cmd('start_phase',f'{pid}进入{phase}阶段',phase=phase)
            if phase=='PLAY':
                # Optional Rende demonstrates a character plugin without embedding its rules here.
                if pid=='P4' and w.players['P1'].alive and len(w.cards_in(pid,'手牌'))>=3:
                    cards=w.cards_in(pid,'手牌')[:2]
                    cmd('activate_skill',f'{pid}发动仁德，把'+ '、'.join(label(c) for c in cards)+'交给P1；放弃基本牌奖励',player=pid,skill='仁德',cards=cards,target='P1')
                for _ in range(30):
                    if w.match_state['ended']: break
                    candidates=[]
                    if w.players[pid].hp<w.players[pid].max_hp:
                        candidates += [(c,[pid]) for c in hand(pid,'桃')]
                    enemies=[p for p in w.players if w.players[p].alive and w.players[p].team!=w.players[pid].team]
                    enemies.sort(key=lambda p:(w.players[p].hp,p))
                    candidates += [(c,[target]) for c in w.cards_in(pid,'手牌') if w.effective(c,'name',pid) in ('杀','火杀','雷杀') for target in enemies]
                    played=False
                    for c,targets in candidates:
                        try: cmd('use_card',f'{pid}使用{label(c)}，目标'+','.join(targets),player=pid,uid=c,targets=targets)
                        except RuleError: continue
                        settle(); played=True; break
                    if not played: break
            if w.match_state['ended']: break
            if phase=='DISCARD':
                excess=max(0,len(w.cards_in(pid,'手牌'))-w.hand_limit(pid))
                if excess:
                    cards=w.cards_in(pid,'手牌')[:excess]
                    cmd('move_cards',f'{pid}弃牌：'+ '、'.join(label(c) for c in cards),uids=cards,zone='DISCARD_PILE',reason='discard',actor=pid)
            cmd('end_phase',f'{pid}结束{phase}阶段')
        if w.match_state['ended']: break
        cmd('end_turn',f'{pid}结束回合')
    if not w.match_state['ended']: raise RuntimeError('No winner within safety bound')
    replay_equal=w.digest()==w.replay().digest()
    assert replay_equal
    lines += ['',f'胜方：队伍{w.match_state["winner"]}；共{w.turn_state["number"]}回合、{len(actions)}条行动、{len(w.events)}个事件。',
              '回放校验：最终状态摘要完全一致。']
    output=ROOT/'模拟日志'; output.mkdir(exist_ok=True)
    (output/'标包示例对局.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    report={'seed':seed,'templates':ids,'driver':'fixed demo choices; not trained AI',
            'mode_profile':w.PROFILE,'acceptance_scope':'world closed-loop example, not full character acceptance',
            'match_state':w.match_state,'turns':w.turn_state['number'],'replay_equal':replay_equal,
            'final_digest':w.digest(),'actions':actions,'events':[asdict(e) for e in w.events]}
    (output/'标包示例对局.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:report[k] for k in ('seed','match_state','turns','replay_equal')},ensure_ascii=True))


if __name__=='__main__': run()

