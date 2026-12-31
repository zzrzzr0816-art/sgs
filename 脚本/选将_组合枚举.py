# -*- coding: utf-8 -*-
import json, os, itertools, sys
os.chdir(r'D:\sgs')
D = json.load(open(r'规则资产\选将_3框数据.json', encoding='utf-8'))
ROUND = int(sys.argv[1]) if len(sys.argv) > 1 else 5

def surv(hp, cap):
    return (min(hp, 4) * 2 + max(hp - 4, 0) + (cap - hp) * 0.3) / 8.0

def base(g):
    return (g['out'] + g['ctrl'] * 0.5 + g['sup'] * 0.5 + g['bad']) * surv(g['hp'], g['cap'])

def score(g):
    return base(g) + g['core'] * 0.2 * (ROUND - 1)

SEAT = ['1号', '2号', '3号', '4号']
PAIRS = [(0, 3), (3, 0), (1, 2), (2, 1)]

print('# 第 %d 轮估值（累积溢价 = 核心度 × 0.2 × %d）' % (ROUND, ROUND - 1))
for fname, F in D['frames'].items():
    G = F['generals']; S = F.get('synergy', {})
    print('\n## ' + fname)
    top = sorted(G.items(), key=lambda kv: -score(kv[1]))[:5]
    print('单将: ' + '  '.join('%s %.2f' % (n, score(g)) for n, g in top))
    rows = []
    for a, b in itertools.combinations(G.keys(), 2):
        syn = S.get(a + '|' + b, S.get(b + '|' + a, 0.0))
        for ia, ib in PAIRS:
            sa = score(G[a]) * G[a]['pos'][ia]
            sb = score(G[b]) * G[b]['pos'][ib]
            rows.append((sa + sb + syn, a, b, ia, ib, syn))
    rows.sort(key=lambda x: -x[0])
    for i, r in enumerate(rows[:4], 1):
        tot, a, b, ia, ib, syn = r
        print('  %d. %.3f  %s(%s) + %s(%s)  协同%.2f' % (i, tot, a, SEAT[ia], b, SEAT[ib], syn))
