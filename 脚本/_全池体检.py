# -*- coding: utf-8 -*-
"""临时：全池 62128 对完整性 + 耗时 + 分布检查。"""
import itertools
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import 选将引擎 as E

t0 = time.time()
P = E.build()
w, scale, src = E.load_weights()
G = len(P['names'])
print('build 用时 %.2fs，武将 %d' % (time.time() - t0, G))

t1 = time.time()
syn = []
bad = 0
for i, j in itertools.combinations(range(G), 2):
    v = E.pair_synergy(P, w, i, j, scale)[0]
    if v != v or abs(v) > 10:
        bad += 1
    syn.append(v)
print('全池 %d 对，用时 %.2fs，异常 %d' % (len(syn), time.time() - t1, bad))

syn.sort()
def q(p):
    return syn[int(p * (len(syn) - 1))]
print('联动分布 p05=%.2f p50=%.2f p90=%.2f p99=%.2f max=%.2f'
      % (q(.05), q(.5), q(.9), q(.99), syn[-1]))
print('正向占比 %.1f%%  负向占比 %.1f%%'
      % (100.0 * sum(1 for v in syn if v > 0.05) / len(syn),
         100.0 * sum(1 for v in syn if v < -0.05) / len(syn)))

# 10 框枚举耗时
import random
rng = random.Random(7)
box = rng.sample(range(G), 10)
t2 = time.time()
for _ in range(20):
    E.choose(P, w, scale, box, top=5)
print('10 框枚举单次 %.1f ms' % ((time.time() - t2) / 20 * 1000))
t3 = time.time()
E.refresh_plan(P, w, scale, box, E.choose(P, w, scale, box, top=1)[1][0]['total'])
print('刷新规划单次 %.2fs' % (time.time() - t3))