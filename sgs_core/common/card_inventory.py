"""记牌器：按实体牌台账统计每种牌的已知去向。

计数只来自可验证的牌位。台账（``CardFlowLedger``）为牌库里每张实体牌
维护唯一位置：没被识别过的牌仍是 DRAW/DECK，可能是牌堆，也可能是别人
未公开的手牌，所以这里显示“未见”，不谎称“牌堆剩余”。

角色技能会改变牌位（如巨象获得别人打出的【南蛮入侵】、祸首从弃牌堆取回
南蛮）。情况日志把这些规则明确的移动放进 ``skill_moves``，这里把它从
弃牌堆/处理区改标为“技能持有”，避免记牌器把牌算在错误的位置。
"""
from __future__ import annotations

SEAT_NUMBER = {'SELF': 1, 'RIGHT': 2, 'TOP': 3, 'LEFT': 4}

# 台账 zone → 记牌器分组。
DISCARD_ZONES = {'DISCARD'}
PROCESSING_ZONES = {'PROCESSING', 'PENDING', 'UNKNOWN'}
# 规则明确会离开弃牌堆的技能转移。
SKILL_SOURCE_ZONES = {'DISCARD', 'PROCESSING', 'PENDING', 'UNKNOWN'}


def _seat_text(role, board):
    if role not in SEAT_NUMBER:
        return '未知座位'
    name = ((board or {}).get(role) or {}).get('general_name')
    return f"{SEAT_NUMBER[role]}号位·{name}" if name else f"{SEAT_NUMBER[role]}号位"


def build(flow, frame):
    """从实体牌台账生成记牌器行；没有台账时返回 None。"""
    entries = getattr(flow, 'entries', None)
    if not entries:
        return None
    if isinstance(entries, dict):
        entries = entries.values()
    situation = frame.get('situation') or {}
    moves = {}
    for move in situation.get('skill_moves') or ():
        key = (move.get('card'), move.get('suit'), move.get('rank'))
        moves[key] = move
    board = frame.get('board') or {}
    rows = {}
    total = 0
    for entry in entries:
        name = entry.get('name')
        if not name:
            continue
        row = rows.setdefault(name, {
            'name': name, 'total': 0, 'unseen': 0, 'discard': 0,
            'processing': 0, 'known': 0, 'skill': 0, 'skill_note': ''})
        row['total'] += 1
        total += 1
        zone = entry.get('zone')
        state = entry.get('state')
        move = moves.get((name, entry.get('suit'), entry.get('rank')))
        if move is not None and zone in SKILL_SOURCE_ZONES:
            row['skill'] += 1
            row['skill_note'] = (f"{move.get('skill')}→"
                                 f"{_seat_text(move.get('to'), board)}")
        elif state == 'DECK' and zone == 'DRAW':
            row['unseen'] += 1
        elif zone in DISCARD_ZONES:
            row['discard'] += 1
        elif zone in PROCESSING_ZONES:
            row['processing'] += 1
        else:
            row['known'] += 1
    order = sorted(rows.values(), key=lambda row: (row['unseen'] == 0, row['name']))
    return {'status': 'READY', 'total': total, 'rows': order}
