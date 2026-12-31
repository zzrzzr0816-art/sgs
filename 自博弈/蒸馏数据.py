# -*- coding: utf-8 -*-
"""把 LLM（match_demo）的对局审计转换成策略网络训练数据。

用法：
    python -X utf8 自博弈/蒸馏数据.py --reports 运行日志/LLM对局_*.json --out 输出报告/蒸馏
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 世界模型.card_models import rule_for  # noqa: E402

TYPE_MAP = {
    'use_card': ('USE_CARD', 'use_card'),
    'activate_skill': ('ACTIVATE_SKILL', 'activate_skill'),
    'end_play_phase': ('END_PLAY_PHASE', 'end_phase'),
    'decline_response': ('PASS', 'respond'),
    'choose_cards': ('SELECT_CARD', 'select_card'),
    'recast_card': ('USE_SKILL_CARD', 'use_card'),
    'play_card': ('RESPOND', 'respond'),
}


def load_uid_map():
    path = ROOT / '卡牌数据' / 'golden_2v2.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    mapping = {}
    for copy in data['copies']:
        mapping[copy['catalog_copy_id']] = copy['printed_name']
    return mapping


def candidate_row(candidate, uid_map):
    ctype = str(candidate.get('type') or '')
    type_name, operation = TYPE_MAP.get(ctype, (ctype.upper(), ctype))
    card = candidate.get('effective_card_name')
    if not card and candidate.get('card_uid'):
        card = uid_map.get(candidate['card_uid'])
    category = None
    if card:
        try:
            category = (rule_for(card) or {}).get('category')
        except Exception:
            category = None
    materials = candidate.get('subcards') or candidate.get('costs') or []
    return {
        'type': type_name,
        'operation': operation,
        'card': card,
        'category': category,
        'skill': str(candidate.get('source_skill') or ''),
        'targets': [str(t) for t in (candidate.get('targets') or [])],
        'materials': len(materials),
    }


def request_candidates(request):
    candidates = request.get('legal_candidates')
    if candidates:
        return candidates
    table = request.get('legal_candidate_table') or {}
    columns = table.get('columns') or []
    rows = []
    for row in table.get('rows') or []:
        item = {}
        for pair in row:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                index, value = pair
                if isinstance(index, int) and 0 <= index < len(columns):
                    item[columns[index]] = value
        rows.append(item)
    return rows


def convert_report(report, uid_map):
    winner = report.get('winning_team')
    if not isinstance(winner, list) or not winner:
        return None
    winner_team = 0 if 'P1' in winner else 1
    decisions = []
    for audit in report.get('model_audit') or []:
        request = audit.get('visible_request') or {}
        state = request.get('visible_state') or {}
        decision = audit.get('decision') or {}
        if decision.get('source') != 'llm':
            continue
        candidates = request_candidates(request)
        chosen = decision.get('candidate_id')
        if not candidates or chosen is None:
            continue
        index = next((i for i, c in enumerate(candidates)
                      if c.get('candidate_id') == chosen), None)
        if index is None:
            continue
        players = state.get('players') or {}
        teams = state.get('teams') or [['P1', 'P4'], ['P2', 'P3']]
        actor = state.get('actor') or audit.get('actor')
        actor_team = 0 if actor in teams[0] else 1
        decisions.append({
            'round': int(state.get('round_id') or 0),
            'phase': str(state.get('current_phase') or '').upper(),
            'actor': actor,
            'actor_team': actor_team,
            'hp': {p: int(players.get(p, {}).get('hp') or 0) for p in ('P1', 'P2', 'P3', 'P4')},
            'hand': {p: int(players.get(p, {}).get('hand_count') or 0) for p in ('P1', 'P2', 'P3', 'P4')},
            'alive': {p: bool(players.get(p, {}).get('alive')) for p in ('P1', 'P2', 'P3', 'P4')},
            'deck': 0,
            'discard': 0,
            'action_count': len(candidates),
            'pending': bool((state.get('response_window') or {}).get('active')),
            'explored': False,
            'candidates': [candidate_row(c, uid_map) for c in candidates],
            'chosen_index': index,
        })
    if not decisions:
        return None
    return {
        'seed': report.get('seed'),
        'winner_team': winner_team,
        'decisions': decisions,
        'source': 'llm_distillation',
        'model': 'deepseek-flash',
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--reports', nargs='+', required=True)
    ap.add_argument('--out', type=Path, default=ROOT / '输出报告' / '蒸馏')
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    uid_map = load_uid_map()
    rows = []
    for pattern in args.reports:
        for name in sorted(glob.glob(pattern)):
            path = Path(name)
            report = json.loads(path.read_text(encoding='utf-8'))
            row = convert_report(report, uid_map)
            if row:
                rows.append(row)
    out = args.out / f'策略数据_蒸馏_{int(time.time())}.jsonl'
    with out.open('w', encoding='utf-8') as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')
    decisions = sum(len(row['decisions']) for row in rows)
    print(json.dumps({'reports': len(rows), 'decisions': decisions, 'out': str(out)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
