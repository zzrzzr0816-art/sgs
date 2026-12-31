# -*- coding: utf-8 -*-
"""导出 109 个上榜武将的模型分、实际档位和主要因子，供逐将归因。"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

TIERS = ['70', '60', '55', '50', '45', 'GG']


def main():
    anchors = S.load_anchors()
    seen = {}
    order = []
    for tier in TIERS:
        for gid in anchors['tiers'].get(tier, []):
            if gid not in seen:
                seen[gid] = tier
                order.append(gid)
    scores = {gid: S.overall_score(gid) for gid in order}
    ranked = sorted(order, key=lambda gid: -scores[gid])
    rank = {gid: i + 1 for i, gid in enumerate(ranked)}
    out = ROOT / '输出报告' / '拟合归因_109.csv'
    with out.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.writer(handle)
        writer.writerow(['name', 'actual_tier', 'score', 'rank_in_109',
                         'top_factors', 'key_skills', 'hp', 'archetypes'])
        for gid in order:
            name = S.POOL[gid]['name']
            data = S.profile(gid)
            factors = S.score_factors(data)
            contributions = sorted(
                ((key, factors[key] * S.FACTOR_WEIGHTS.get(key, 0))
                 for key in factors if key not in ('cost', 'drawback')),
                key=lambda item: -item[1])[:5]
            writer.writerow([
                name, seen[gid], scores[gid], rank[gid],
                '; '.join(f'{key}:{value:.1f}' for key, value in contributions),
                ' / '.join(skill['name'] for skill in S.POOL[gid]['skills']),
                data['hp'], ','.join(S.archetypes(gid)),
            ])
    print(out)
    print('rows', len(order))


if __name__ == '__main__':
    main()
