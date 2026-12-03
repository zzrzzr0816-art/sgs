# -*- coding: utf-8 -*-
"""自博弈评分 v1.1：胜负为主 + 按武将原型加权的表现分。

规则（与用户约定）：
- 胜方：100 + 表现分(0~40)；败方：0 + 表现分(0~30)，不扣分；
- 表现项按武将原型加权：伤害型看伤害、过牌型看过牌/用牌、转化/技能型看技能、
  控制型看拆牌（v1.1 先用技能/用牌近似，后续接入敌方弃牌事件）、辅助/防御看技能；
- 每项归一化封顶，避免刷分。

对外接口：
    score_team(win, metrics, lineup_names) -> (score, perf, detail)
用法（给已有 jsonl 重新评分）：
    python -X utf8 自博弈/评分.py --input 输出报告/自博弈/标将_训练_v1.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
MODEL_DIR = ROOT / '武将建模'

_TEMPLATE_BY_NAME = None
_TAGS_CACHE = {}
_ID_MAP = None


def id_name_map():
    """标将 ltk id → 中文名（旧数据没有 ltk_names 时用于回填）。"""
    global _ID_MAP
    if _ID_MAP is None:
        path = ROOT / '自博弈' / '标将_id映射.json'
        try:
            _ID_MAP = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            _ID_MAP = {}
    return _ID_MAP


def template_by_name():
    global _TEMPLATE_BY_NAME
    if _TEMPLATE_BY_NAME is None:
        pool = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']
        _TEMPLATE_BY_NAME = {g['name']: g['id'] for g in pool if g.get('name')}
    return _TEMPLATE_BY_NAME


def general_tags(name):
    """武将原型标签（0~1），来自 算法包.archetypes.classify(runtime skills)。"""
    if name in _TAGS_CACHE:
        return _TAGS_CACHE[name]
    tags = {}
    try:
        template = template_by_name().get(name)
        if template:
            data = json.loads((MODEL_DIR / f'{template}.json').read_text(encoding='utf-8-sig'))
            skills = [s for s in (data.get('skills') or ())
                      if s.get('status') == 'EXECUTABLE']
            from 算法包.archetypes import classify
            result = classify(skills)
            tags = dict(result.get('tags') or {})
    except Exception:
        tags = {}
    _TAGS_CACHE[name] = tags
    return tags


def team_archetype(lineup_names):
    """队友两人标签取平均并归一化权重。"""
    keys = ('damage', 'draw', 'control', 'support', 'heal', 'defense',
            'growth', 'sell_hp', 'multi_slash')
    total = {key: 0.0 for key in keys}
    count = 0
    for name in lineup_names or ():
        tags = general_tags(name)
        if tags:
            count += 1
            for key in keys:
                total[key] += float(tags.get(key) or 0.0)
    if count:
        for key in keys:
            total[key] /= count
    # 表现项权重：伤害/过牌(用牌)/技能/攻击牌
    w_damage = 0.25 + 0.5 * total.get('damage', 0) + 0.1 * total.get('multi_slash', 0)
    w_draw = 0.2 + 0.5 * total.get('draw', 0)
    w_skill = 0.2 + 0.4 * total.get('support', 0) + 0.3 * total.get('heal', 0) \
        + 0.3 * total.get('growth', 0)
    w_attack = 0.15 + 0.2 * total.get('damage', 0)
    weight_sum = w_damage + w_draw + w_skill + w_attack
    return {'damage': w_damage / weight_sum, 'draw': w_draw / weight_sum,
            'skill': w_skill / weight_sum, 'attack': w_attack / weight_sum,
            'tags': total}


def _cap(value, limit):
    try:
        value = float(value or 0)
    except (TypeError, ValueError):
        value = 0.0
    return max(0.0, min(1.0, value / limit))


def score_team(win, metrics, lineup_names):
    """返回 (final_score, perf, detail)。"""
    metrics = metrics or {}
    weights = team_archetype(lineup_names)
    parts = {
        'damage': _cap(metrics.get('damage'), 12),
        'draw': _cap(metrics.get('uses'), 20),
        'skill': _cap(metrics.get('skills'), 15),
        'attack': _cap(metrics.get('attack_cards'), 10),
    }
    perf = 40.0 * sum(weights[key] * parts[key] for key in parts)
    if not win:
        perf = min(perf, 30.0)  # 败方表现分上限更低，但绝不扣分
    perf = round(perf, 2)
    final = round((100.0 if win else 0.0) + perf, 2)
    detail = {'weights': {k: round(v, 3) for k, v in weights.items() if k != 'tags'},
              'parts': {k: round(v, 3) for k, v in parts.items()}}
    return final, perf, detail


def rescore_row(row):
    if not isinstance(row, dict) or row.get('error'):
        return row
    ltk_of = row.get('ltk_names') or {}
    lineup = row.get('lineup') or []
    # lineup 是 ltk id；转回中文名用于原型标签
    name_by_ltk = {v: k for k, v in (ltk_of or {}).items()}
    fallback = id_name_map()
    names = [name_by_ltk.get(gid) or fallback.get(gid, gid) for gid in lineup]
    metrics = row.get('metrics') or {}
    winner = row.get('winner_team')
    out = dict(row)
    out['scores_v11'] = {}
    out['perf_v11'] = {}
    for team in (0, 1):
        team_names = [names[i] for i, gid in enumerate(lineup)
                      if i in ((0, 3) if team == 0 else (1, 2))]
        final, perf, detail = score_team(winner == team, metrics.get(str(team)) or metrics.get(team) or {},
                                         team_names)
        out['scores_v11'][str(team)] = final
        out['perf_v11'][str(team)] = perf
        out.setdefault('score_detail', {})[str(team)] = detail
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--out', type=Path, default=None)
    args = ap.parse_args()
    rows = []
    for line in args.input.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    scored = [rescore_row(row) for row in rows]
    out = args.out or args.input.with_name(args.input.stem + '_scored.jsonl')
    with out.open('w', encoding='utf-8') as f:
        for row in scored:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    decided = [r for r in scored if r.get('winner_team') is not None]
    print(json.dumps({'rows': len(scored), 'decided': len(decided),
                      'team0_wins': sum(1 for r in decided if r['winner_team'] == 0),
                      'team1_wins': sum(1 for r in decided if r['winner_team'] == 1),
                      'avg_score': {t: round(sum(r['scores_v11'][t] for r in decided) / max(1, len(decided)), 2)
                                    for t in ('0', '1')},
                      'out': str(out)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
