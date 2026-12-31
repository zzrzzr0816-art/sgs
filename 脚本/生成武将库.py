# -*- coding: utf-8 -*-
"""生成每个武将的库：技能标签、依赖牌、被克制概率、四位置评分。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

rows = []
for gid, row in S.POOL.items():
    p = S.profile(gid)
    rows.append({
        'id': gid,
        'name': row.get('name') or gid,
        'hp': p['hp'],
        'archetypes': list(S.archetypes(gid)),
        'counter_pressure': round(S.counter_pressure(gid), 3),
        'dependencies': p['dependencies'],
        'key_cards': p['key_cards'],
        'deck_ratio': p['deck_support'],
        'strategy': p['strategy'],
        'scores': {seat: S.seat_score(gid, seat) for seat in S.SEATS},
        'strengths': [name for name, value in S.score_factors(p).items()
                      if name not in ('cost', 'drawback') and value >= 1.0],
        'weaknesses': [name for name, value in S.score_factors(p).items()
                       if name in ('drawback', 'cost') and value >= 1.0],
    })
rows.sort(key=lambda item: -max(item['scores'].values()))
out = ROOT / '输出报告' / '武将库.json'
out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps({'out': str(out), 'generals': len(rows)}, ensure_ascii=False))
for item in rows[:10]:
    print(item['name'], item['scores'], round(item['counter_pressure'], 2),
          item['archetypes'])
