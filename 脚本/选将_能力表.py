# -*- coding: utf-8 -*-
"""
22 选将（能力表版）
====================
数据源换成 规则资产/武将能力_全量.json（351 将，五维 + 总分）。
座位适配由五维推算，不再依赖旧 CSV 的位1~位4。

组合分 = 两人均分 + 0.55×座位适配/2 + 联动分 + 0.45×互补

用法：
  python -X utf8 脚本\选将_能力表.py 神陆逊 刘焉 极孙尚香 谋张飞 周瑜 ...
  python -X utf8 脚本\选将_能力表.py --demo     随机 5 框
  python -X utf8 脚本\选将_能力表.py --all      200 框强度分布自检
"""
import io
import json
import random
import sys
from itertools import combinations
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = Path(r'D:\sgs')
CAP_FILE = ROOT / '规则资产' / '武将能力_全量.json'
TAG_FILE = ROOT / '规则资产' / '联动标签.json'

POS_W = 0.55
CROSS_W = 0.70
COMP_W = 0.45
CROSS_CAP = 1.2

F = {}
LK = {}


def load():
    d = json.load(open(CAP_FILE, encoding='utf-8'))['generals']
    for n, g in d.items():
        a = g['ability']
        dv, w, s, c, p = a['damage'], a['draw'], a['survive'], a['control'], a['support']
        F[n] = dict(
            total=g['total'], hp=g['hp'], src=g['source'],
            off=dv, draw=w, surv=s, ctrl=c, supp=p,
            p1=(0.60 * dv + 0.20 * w + 0.20 * s) / 5 * 1.5,
            p2=(0.50 * s + 0.25 * w + 0.25 * p) / 5 * 1.5,
            p3=(0.50 * dv + 0.30 * c + 0.20 * s) / 5 * 1.5,
            p4=(0.50 * s + 0.30 * p + 0.20 * w) / 5 * 1.5,
        )
    return json.load(open(TAG_FILE, encoding='utf-8'))


def cross_pairs(a, b):
    GA = LK.get('generals', {}).get(a) or {}
    GB = LK.get('generals', {}).get(b) or {}
    Ta, Tb = set(GA.get('tags') or []), set(GB.get('tags') or [])
    Wa, Wb = GA.get('why') or {}, GB.get('why') or {}
    hits, seen = [], set()
    for gs, gn, w, note in LK.get('rules') or []:
        for x, xt, xw, y, yt, yw in ((a, Ta, Wa, b, Tb, Wb), (b, Tb, Wb, a, Ta, Wa)):
            if gs in xt and gn in yt:
                k = (gs, gn, frozenset((x, y)))
                if k in seen:
                    continue
                seen.add(k)
                hits.append(dict(src=x, src_tag=gs, dst=y, dst_tag=gn, note=note, w=w,
                                 ev=xw.get(gs, ''), ev2=yw.get(gn, '')))
    return hits


def complement(a, b):
    A, B = F[a], F[b]
    s = 0.0
    for x, y in ((A, B), (B, A)):
        if x['off'] >= 2.0 and y['surv'] >= 1.2:
            s += 0.6
        if x['off'] >= 2.0 and y['supp'] >= 1.2:
            s += 0.6
        if x['ctrl'] >= 1.5 and y['off'] >= 2.0:
            s += 0.4
    if A['hp'] <= 3 and B['hp'] <= 3 and A['surv'] < 1.2 and B['surv'] < 1.2:
        s -= 0.8
    return s


def seat_fit(a, b, group):
    A, B = F[a], F[b]

    def pair(x, y):
        return x + y - 0.6 * ((x < 0.3) + (y < 0.3))

    if group == '14':
        direct, swap = pair(A['p1'], B['p4']), pair(B['p1'], A['p4'])
    else:
        direct, swap = pair(A['p2'], B['p3']), pair(B['p2'], A['p3'])
    return (direct, (a, b)) if direct >= swap else (swap, (b, a))


LABELS = {'14': '1号位+4号位', '23': '2号位+3号位'}


def evaluate(a, b, group=None):
    hits = cross_pairs(a, b)
    cs = min(CROSS_CAP, sum(h['w'] for h in hits))
    comp = complement(a, b)
    best = None
    for g in ([group] if group else ['14', '23']):
        sf, order = seat_fit(a, b, g)
        s = ((F[a]['total'] + F[b]['total']) / 2.0 + POS_W * sf / 2.0 + cs + COMP_W * comp)
        cand = dict(score=s, group=g, label=LABELS[g], order=order,
                    seat=sf, cross=cs, comp=comp, hits=hits)
        if best is None or cand['score'] > best['score']:
            best = cand
    return best


def best_for(box, group):
    best = None
    for a, b in combinations(box, 2):
        ev = evaluate(a, b, group)
        if best is None or ev['score'] > best[0]['score']:
            best = (ev, a, b)
    return best


def frame_tag(top2):
    """绝对阈值，按当前能力表标定（全局中位约 3.9，强将集中在 8~13）"""
    if top2 >= 10.0:
        return '强框', 3.88
    if top2 >= 8.0:
        return '好框', 3.88
    if top2 >= 6.0:
        return '平框', 3.88
    return '弱框', 3.88


def show(box):
    box = [n for n in box if n in F]
    print('将框（%d）：%s' % (len(box), '、'.join(box)))
    order = sorted(box, key=lambda x: -F[x]['total'])
    top2 = sum(F[x]['total'] for x in order[:2]) / 2.0
    tag, p50 = frame_tag(top2)
    print('框强度 前二均分 %.2f ｜ 全局中位 %.2f ｜ %s' % (top2, p50, tag))
    print()

    r14, r23 = best_for(box, '14'), best_for(box, '23')
    if not r14 or not r23:
        print('  （将框不足两人）')
        return
    picks = sorted([r14, r23], key=lambda t: -t[0]['score'])

    if set(picks[0][1:]) == set(picks[1][1:]):
        a, b = picks[0][1], picks[0][2]
        e14, e23 = evaluate(a, b, '14'), evaluate(a, b, '23')
        print('★ 同一对两种坐法都成立')
        print('    抽到 1/4：%s 坐1、%s 坐4   组合分 %.2f' % (e14['order'][0], e14['order'][1], e14['score']))
        print('    抽到 2/3：%s 坐2、%s 坐3   组合分 %.2f' % (e23['order'][0], e23['order'][1], e23['score']))
    else:
        for ev, x, y in picks:
            a, b = ev['order']
            print('★ %s  %s ／ %s  组合分 %.2f ｜ 座位 %.2f ｜ 联动 +%.2f ｜ 互补 %+.2f'
                  % (ev['label'], a, b, ev['score'], ev['seat'], ev['cross'], ev['comp']))
    print()

    ev = picks[0][0]
    # 前三组合，方便看差距有多大
    pool = []
    for a, b in combinations(box, 2):
        pool.append((evaluate(a, b), a, b))
    pool.sort(key=lambda t: -t[0]['score'])
    seen, top3 = set(), []
    for e2, x2, y2 in pool:
        k = frozenset((x2, y2))
        if k in seen:
            continue
        seen.add(k)
        top3.append((e2, x2, y2))
        if len(top3) >= 3:
            break
    print('   备选前三：')
    for i, (e2, x2, y2) in enumerate(top3, 1):
        st = ('1', '4') if e2['group'] == '14' else ('2', '3')
        print('     %d. %s + %s   %.2f   （%s号位 %s，%s号位 %s）'
              % (i, x2, y2, e2['score'], st[0], e2['order'][0], st[1], e2['order'][1]))
    print()
    if ev['hits']:
        for h in ev['hits']:
            print('   联动：%s（%s）→ %s（%s）  +%.1f  [%s]'
                  % (h['src'], h['ev'], h['dst'], h['ev2'], h['w'], h['note']))
    else:
        print('   联动：无——纯靠单体强度相加')

    chosen = set()
    for _, x, y in picks:
        chosen.update((x, y))
    print()
    print('   将框明细：')
    for x in order:
        g = F[x]
        print('     %-8s %5.2f   %s  位1 %.2f·位2 %.2f·位3 %.2f·位4 %.2f%s'
              % (x, g['total'], g['src'], g['p1'], g['p2'], g['p3'], g['p4'],
                 '  ← 选' if x in chosen else ''))
    print('=' * 78)


if __name__ == '__main__':
    LK = load()
    args = sys.argv[1:]
    if args and args[0] == '--all':
        random.seed(7)
        pool = list(F.keys())
        stat = {}
        for _ in range(200):
            box = random.sample(pool, 10)
            o = sorted(box, key=lambda x: -F[x]['total'])
            t, _ = frame_tag(sum(F[x]['total'] for x in o[:2]) / 2.0)
            stat[t] = stat.get(t, 0) + 1
        print(stat)
    elif args and args[0] != '--demo':
        show(args)
    else:
        random.seed(20261210)
        pool = list(F.keys())
        for _ in range(4):
            show(random.sample(pool, 10))
