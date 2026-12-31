# -*- coding: utf-8 -*-
"""把一局本地自博弈按人类可读的方式打印出来（看懂 AI 在选什么、结算发生了什么）。

用法：
    python -X utf8 脚本/训练/讲解单局.py --seed 123456
    python -X utf8 脚本/训练/讲解单局.py --seed 123456 --limit 40   # 只看前 40 个决策
    python -X utf8 脚本/训练/讲解单局.py --seed 123456 --full      # 自动推进阶段也打印
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld  # noqa: E402
from 世界模型.agent_api import controller  # noqa: E402
from 决策引擎 import play_policy  # noqa: E402
from 自博弈.GameWorld训练 import biao_templates, name_of  # noqa: E402

PHASE_CN = {
    'PREPARE': '准备', 'JUDGE': '判定', 'DRAW': '摸牌', 'PLAY': '出牌',
    'DISCARD': '弃牌', 'END': '结束', 'FINISH': '结束', '': '',
}
TYPE_CN = {
    'USE_CARD': '使用牌', 'ACTIVATE_SKILL': '发动技能', 'END_PLAY_PHASE': '结束出牌',
    'ADVANCE_PHASE': '推进阶段', 'PASS': '不出/不响应', 'RESPOND': '响应',
    'DISCARD': '弃牌', 'START_TURN': '回合开始', 'END_TURN': '回合结束',
    'SELECT_CARD': '选牌', 'USE_EQUIPMENT': '使用装备', 'USE_SKILL_CARD': '技能牌',
    'USE_WEAPON_CARD': '武器技', 'CONTINUE': '继续', 'RESCUE': '求桃/救援',
    'REVEAL_CARD': '亮牌', 'PAY_COST': '支付费用', 'CHOOSE': '选择',
    'FOLLOWUP_SLASH': '追加杀',
}
SIMPLE_TYPES = ('ADVANCE_PHASE', 'START_TURN', 'END_TURN', 'CONTINUE')
SEATS = ('P1', 'P2', 'P3', 'P4')
TEAM_OF = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}
SUIT = {'spade': '♠', 'heart': '♥', 'club': '♣', 'diamond': '♦'}
RANK = {1: 'A', 11: 'J', 12: 'Q', 13: 'K'}


def card_text(name, suit, rank):
    rank = RANK.get(rank, str(rank))
    return '%s%s%s' % (name or '?', SUIT.get(suit, '?'), rank)


def view_text(view):
    if not isinstance(view, dict):
        return str(view)
    return card_text(view.get('name'), view.get('suit'), view.get('rank'))


def card_name_of(world, uid):
    if isinstance(uid, dict):
        uid = (uid.get('subcards') or [None])[0] or uid.get('card')
    if isinstance(uid, (list, tuple)):
        uid = uid[0] if uid else None
    if isinstance(uid, str) and uid in world.cards:
        return getattr(world.cards[uid], 'printed_name', None)
    return None


def uid_text(world, uid):
    card = world.cards.get(uid) if isinstance(uid, str) else None
    if card is None:
        return card_name_of(world, uid) or str(uid)
    return card_text(card.printed_name, card.printed_suit, card.printed_rank)


def describe(world, action):
    t = str(action.get('type') or '')
    p = action.get('parameters') or {}
    bits = [TYPE_CN.get(t, t)]
    if p.get('uid'):
        bits.append('「%s」' % uid_text(world, p.get('uid')))
    if p.get('cards'):
        names = [uid_text(world, c) for c in p['cards']]
        bits.append('材料=' + '/'.join(names))
    if p.get('skill'):
        bits.append('技能=' + str(p['skill']))
    targets = p.get('targets') or ([p['target']] if p.get('target') else [])
    if targets:
        bits.append('目标=' + ','.join(str(x) for x in targets))
    return ' '.join(bits)


def event_lines(world, start):
    """把 [start:] 之后新产生的事件渲染成人类可读的行。"""
    lines = []
    for event in world.events[start:]:
        et = str(getattr(event, 'event_type', '') or '')
        src = getattr(event, 'source', None)
        tgt = getattr(event, 'target', None)
        payload = getattr(event, 'payload', {}) or {}
        if et == 'TURN_START':
            lines.append('—— 第 %s 回合：%s ——' % (payload.get('round_number', '?'), src))
        elif et == 'CARD_USE':
            targets = payload.get('targets') or []
            tail = (' → ' + ','.join(str(t) for t in targets)) if targets else ''
            text = view_text(payload.get('card_view'))
            card = getattr(event, 'card', None)
            if isinstance(card, str) and card in world.cards:
                physical = world.cards[card]
                printed = card_text(physical.printed_name, physical.printed_suit, physical.printed_rank)
                if printed != text:
                    # 花色/点数被技能改过（例如小乔「红颜」把黑桃当红桃）
                    text += '（印刷%s）' % printed
            lines.append('  %s 使用 %s%s' % (src, text, tail))
        elif et == 'CARD_RESPONSE':
            card = getattr(event, 'card', None)
            if not card:
                continue
            lines.append('  %s 打出 %s' % (src, uid_text(world, card)))
        elif et == 'DAMAGE':
            amount = payload.get('final_amount', payload.get('amount'))
            cause = payload.get('card_view')
            tail = ('（%s）' % view_text(cause)) if cause else ''
            lines.append('  %s → %s 受到 %s 点伤害%s' % (src, tgt, amount, tail))
        elif et == 'RECOVER':
            lines.append('  %s 回复 %s 点体力' % (src, payload.get('actual_amount', payload.get('amount'))))
        elif et == 'JUDGMENT':
            purpose = (payload.get('purpose') or {}).get('name') or ''
            lines.append('  判定：%s（%s）' % (view_text(payload.get('revealed_attributes')), purpose))
        elif et == 'SKILL_ACTIVATE':
            cards = payload.get('cards') or []
            lines.append('  %s 发动 %s（%d 张牌）' % (src, payload.get('skill_id'), len(cards)))
        elif et == 'DELAYED_TRICK':
            lines.append('  %s 判定区：%s' % (tgt or '', view_text(payload.get('card_view'))))
        elif et == 'PHASE_SKIP':
            who = src or tgt or ''
            lines.append('  %s 跳过%s阶段' % (who, PHASE_CN.get(payload.get('phase'), payload.get('phase'))))
        elif et == 'DEATH':
            lines.append('  %s 阵亡' % src)
        elif et == 'MATCH_END':
            lines.append('  对局结束：队%s 胜' % (int(payload.get('winner', 0)) + 1))
        elif et == 'CARD_MOVE':
            to = payload.get('to') or []
            if payload.get('reason') == 'draw' and to and to[0] == 'HAND':
                cards = payload.get('cards') or []
                lines.append('  %s 摸到 %s' % (to[1], '/'.join(uid_text(world, c) for c in cards)))
    return lines


def choose_actor(world):
    pending = getattr(world, '_agent_pending', None)
    if pending:
        return pending.get('owner')
    windows = [w for w in world.response_windows if w.result is None]
    if windows:
        return windows[-1].responder
    return controller(world)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=123456)
    ap.add_argument('--limit', type=int, default=80, help='最多打印多少个决策（0=不限）')
    ap.add_argument('--full', action='store_true', help='连自动推进的阶段也打印')
    ap.add_argument('--events', action='store_true', help='打印全部结算事件（默认只打印摸牌/伤害/判定/技能等关键事件）')
    args = ap.parse_args()

    pool = biao_templates()
    templates = random.Random(args.seed).sample(pool, 4)
    world = GameWorld(templates, seed=args.seed)
    choices = {p + ':' + sid: [False] * 100 for p, sid in world.standard_runtime.installed}
    world.command('start_match', skill_choices=choices)

    print('seed=%d' % args.seed)
    print('座位：', '  '.join('%s=队%d/%s(%d血,%d手牌)' % (
        pid, TEAM_OF[pid] + 1, name_of(templates[i]),
        world.players[pid].hp, len(world.cards_in(pid, '手牌')))
        for i, pid in enumerate(SEATS)))
    print()

    shown = 0
    steps = 0
    event_pos = 0
    while not world.match_state.get('ended') and steps < 4000:
        pending = getattr(world, '_agent_pending', None)
        actor = choose_actor(world)
        if not actor:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
        if not actor:
            print('没有可行动角色，结束')
            break
        actions = world.legal_actions(actor)
        if not actions:
            actor = next((p for p in world.seat_order if world.legal_actions(p)), None)
            if not actor:
                print('没有可行动角色，结束')
                break
            actions = world.legal_actions(actor)
            pending = None if (pending or {}).get('owner') != actor else pending

        if pending:
            action = next((a for a in actions if a.get('type') in ('PASS', 'CHOOSE')), actions[0])
        elif all(str(a.get('type')) in SIMPLE_TYPES for a in actions):
            action = actions[0]
        else:
            action = play_policy.choose_action(world.observe(actor), actions)
            if isinstance(action, tuple):
                action = action[0]

        phase = str((world.phase_state or {}).get('phase') or '')
        interesting = args.full or len(actions) > 1 or str(action.get('type')) not in SIMPLE_TYPES
        if interesting and (args.limit <= 0 or shown < args.limit):
            p = world.players[actor]
            print('%4d  %-2s %-2s HP=%-2d 手=%-2d 可选=%-3d %s' % (
                steps + 1, PHASE_CN.get(phase, phase), actor, p.hp,
                len(world.cards_in(actor, '手牌')), len(actions), describe(world, action)))
            shown += 1

        try:
            world.step(action)
        except Exception as exc:  # noqa: BLE001
            print('结算异常：%s: %s' % (type(exc).__name__, exc))
            break
        steps += 1

        for line in event_lines(world, event_pos):
            print(line)
        event_pos = len(world.events)

    alive = {pid: bool(world.players[pid].alive) for pid in world.players}
    teams = {t: [p for p in ('P1', 'P4') if alive[p]] if t == 0 else [p for p in ('P2', 'P3') if alive[p]]
             for t in (0, 1)}
    winner = 0 if teams[0] and not teams[1] else 1 if teams[1] and not teams[0] else None
    print()
    print('总步数=%d（本次打印 %d 个决策）  胜方=%s' % (
        steps, shown, ('队%d' % (winner + 1)) if winner is not None else '未分胜负'))
    print('终局HP=%s  存活=%s' % ({p: world.players[p].hp for p in SEATS}, alive))


if __name__ == '__main__':
    main()
