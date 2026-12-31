# -*- coding: utf-8 -*-
"""盘点：1) effect type 全分布 2) 各类型覆盖的将数 3) 未计入评分的类型"""
import json, os
from collections import Counter, defaultdict
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))

OUT = {'DAMAGE', 'DAMAGE_BOOST', 'STRIKE_LIMIT', 'CONVERT'}
CTRL = {'DISCARD', 'CONTROL_SKIP', 'RESTRICT', 'DISTANCE', 'STEAL', 'MARK', 'IMMUNE', 'DAMAGE_PREVENT', 'GAIN', 'JUDGE_MODIFY'}
SUP = {'DRAW', 'GIVE', 'HEAL', 'EXTRA_PHASE', 'PEEK', 'RECORD', 'SKILL_GRANT', 'HAND_LIMIT', 'EQUIP_USE'}
KNOWN = OUT | CTRL | SUP

def flat(s):
    o = list(s.get('effects') or [])
    for op in (s.get('options') or []):
        o.extend(op.get('effects') or [])
    return [e for e in o if isinstance(e, dict)]

tc = Counter(); sc = Counter(); tgen = defaultdict(set)
for s in ir:
    for e in flat(s):
        t = e.get('type')
        if not t: continue
        tc[t] += 1
        tgen[t].add(s['general'])

print('=== 全部 effect type（按出现次数） ===')
miss = []
for t, c in tc.most_common():
    tag = '' if t in KNOWN else '  <<< 未计入'
    if t not in KNOWN: miss.append((t, c, len(tgen[t])))
    print('%-22s %4d 次  覆盖 %3d 将%s' % (t, c, len(tgen[t]), tag))

print('\n=== 未计入评分的类型汇总 ===')
tot = 0
for t, c, g in sorted(miss, key=lambda x: -x[1]):
    print('  %-20s %4d 次  %3d 将' % (t, c, g))
    tot += c
print('  合计 %d 次，占总 effect 的 %.1f%%' % (tot, 100.0 * tot / sum(tc.values())))

# 未计入的将有多少个"完全靠未计入类型支撑"
n_only_miss = 0
lst = []
for name, sks in defaultdict(list, {k: [] for k in []}).items(): pass
byg = defaultdict(list)
for s in ir: byg[s['general']].append(s)
for name, sks in byg.items():
    ts = set()
    for s in sks:
        for e in flat(s):
            if e.get('type'): ts.add(e['type'])
    if ts and not (ts & KNOWN):
        n_only_miss += 1
        lst.append(name)
print('\n=== 所有 effect 全部未计入的将：%d 个 ===' % n_only_miss)
print('  ' + '、'.join(lst[:60]))
