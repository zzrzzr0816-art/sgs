# -*- coding: utf-8 -*-
"""
22 选将（IR 版）v2
==================
输入一个将框（默认 10 人），输出最优两人组合 + 明确座位分配 + 是否该刷新。

分数构成（全部来自结构化资产，不读技能原文自由文本规则）：
  单体分    IR计分_武将.csv 的总分（技能 + 自衔接 + 多面 + 血量 − 前提）
  座位适配   位1~位4，按 14 / 23 两种组法取匹配度，并决定谁坐哪
  跨将联动   A 的技能能否给 B 补上发动前提（状态传递，带文本证据）
  定位互补   输出 / 抗压 / 辅助 的互补，双脆皮互撞扣分
  缺前提     自己补不上的发动前提，扣分

设计原则
--------
1. 联动只认"能传给队友的东西"，且必须有原文证据（令其 / 交给 / 横置 / 翻面）。
   宁可漏，不可编——把敌人身上的效果当队友联动是硬伤。
2. 位置不是"谁分高谁坐1"，而是各自最适合的座位，两种组法都算，取全局最优。
3. 刷新判断用全局分位，不拍脑袋定阈值。

用法：
  python -X utf8 脚本\选将_IR.py                          随机 5 框
  python -X utf8 脚本\选将_IR.py 神陆逊 刘焉 极孙尚香 ...   指定将框
  python -X utf8 脚本\选将_IR.py --all                    全量自检
"""
import csv
import io
import json
import random
import re
import sys
from itertools import combinations
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = Path(r'D:\sgs')
CSV_FILE = ROOT / '输出报告' / 'IR计分_武将.csv'
TAG_FILE = ROOT / '规则资产' / '联动标签.json'

POS_W = 0.55       # 座位适配
CROSS_W = 0.70     # 跨武将联动（每条边的权重再乘边强）
COMP_W = 0.45      # 定位互补
UNMET_PEN = 0.7    # 自己补不上的前提
CROSS_CAP = 2.2    # 联动总分上限，防止一条边堆到天上去

# 只有这些动词才可能构成"给队友"的行为
TRANSMIT = re.compile(r'令其|交给|令[^。；]{0,12}?(?:获得|摸|弃|翻面|横置|回复)')
# 纯场上状态：横置、翻面、濒死——这些一定是作用在别人身上也算数
FIELD = {'STATE.CHAINED', 'STATE.FLIPPED', 'STATE.DYING'}

F = {}
LK = {}
RAW = {}


# ---------------------------------------------------------------- 载入
def load_scores():
    out = {}
    for r in csv.DictReader(open(CSV_FILE, encoding='utf-8-sig')):
        out[r['武将']] = dict(
            total=float(r['总分']),
            p1=float(r['位1']), p2=float(r['位2']),
            p3=float(r['位3']), p4=float(r['位4']),
            off=float(r['进攻']), surv=float(r['生存']),
            supp=float(r['辅助']), ctrl=float(r['控制']),
            hp=float(r['体力上限'] or 4),
            gap=r['缺口'].strip(),
        )
    return out


def load_links():
    """标签表 + 匹配矩阵；这是唯一的跨武将联动来源。"""
    d = json.load(open(TAG_FILE, encoding='utf-8'))
    return d


def load_raw():
    return {}


# ---------------------------------------------------------------- 各项打分
def cross_pairs(a, b):
    """A 的能力标签命中 B 的需求标签，就是一条可解释的跨将联动。"""
    GA = LK.get('generals', {}).get(a) or {}
    GB = LK.get('generals', {}).get(b) or {}
    Ta = set(GA.get('tags') or [])
    Tb = set(GB.get('tags') or [])
    Wa = GA.get('why') or {}
    Wb = GB.get('why') or {}
    hits, seen = [], set()
    for gs, gn, w, note in LK.get('rules') or []:
        for x, xt, xw, y, yt, yw in ((a, Ta, Wa, b, Tb, Wb), (b, Tb, Wb, a, Ta, Wa)):
            if gs in xt and gn in yt:
                k = (gs, gn, frozenset((x, y)))
                if k in seen:
                    continue
                seen.add(k)
                hits.append(dict(src=x, src_tag=gs, dst=y, dst_tag=gn,
                                 note=note, w=w,
                                 ev=xw.get(gs, ''), ev2=yw.get(gn, '')))
    return hits


def cross_score(hits):
    return min(CROSS_CAP, sum(h['w'] for h in hits))


def complement(a, b):
    A, B = F[a], F[b]
    s = 0.0
    for x, y in ((A, B), (B, A)):
        if x['off'] >= 2.0 and y['surv'] >= 1.2:
            s += 0.6          # 一个打，一个扛
        if x['off'] >= 2.0 and y['supp'] >= 1.2:
            s += 0.6          # 一个打，一个喂
        if x['ctrl'] >= 1.5 and y['off'] >= 2.0:
            s += 0.4          # 控住再打
    if A['hp'] <= 3 and B['hp'] <= 3 and A['surv'] < 1.2 and B['surv'] < 1.2:
        s -= 0.8              # 双三血无防，开局就崩
    return s


def penalty(a, b):
    return sum(UNMET_PEN for x in (a, b) if F[x]['gap'])


def seat_fit(a, b, group):
    """返回 (适配分, 座位顺序)。14 组：1 号爆发、4 号抗压；23 组：2 号抗压、3 号反制。

    位置分低于 0.3 说明这个人放这个位基本是白板，要罚——否则算法会把纯爆发将
    硬塞进 3 号位，只因为另一个方向更差。
    """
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
    """算一对武将的组合分。group 指定座位组法，不给就在两种里取最优。"""
    hits = cross_pairs(a, b)
    cs = cross_score(hits)
    comp = complement(a, b)
    pen = penalty(a, b)
    best = None
    for g in ([group] if group else ['14', '23']):
        sf, order = seat_fit(a, b, g)
        s = ((F[a]['total'] + F[b]['total']) / 2.0
             + POS_W * sf / 2.0
             + cs + COMP_W * comp - pen)
        cand = dict(score=s, group=g, label=LABELS[g], order=order,
                    seat=sf, cross=cs, comp=comp, pen=pen, hits=hits)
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


def best_n(box, n=3):
    pool = []
    for a, b in combinations(box, 2):
        pool.append((evaluate(a, b), a, b))
    pool.sort(key=lambda t: -t[0]['score'])
    # 同一对武将只保留最好的组法
    seen, out = set(), []
    for ev, a, b in pool:
        k = frozenset((a, b))
        if k in seen:
            continue
        seen.add(k)
        out.append((ev, a, b))
        if len(out) >= n:
            break
    return out


# ---------------------------------------------------------------- 输出
def frame_verdict(top2_avg):
    vals = sorted(x['total'] for x in F.values())
    p50 = vals[len(vals) // 2]
    p75 = vals[int(len(vals) * 0.75)]
    p90 = vals[int(len(vals) * 0.90)]
    if top2_avg >= p90:
        tag = '强框——两个都在全局前 10%'
    elif top2_avg >= p75:
        tag = '好框——有明确可选的强边'
    elif top2_avg >= p50:
        tag = '平框——能打，但吃操作'
    else:
        tag = '弱框——建议刷新'
    return p50, p75, tag


def brief(ev):
    """一行式摘要，1/4 与 2/3 两种情况共用。"""
    a, b = ev['order']
    return ('%s   %s ／ %s   组合分 %.2f ｜ 座位 %.2f 联动 +%.2f 互补 %+.2f'
            % (ev['label'], a, b, ev['score'], ev['seat'], ev['cross'], ev['comp']))


def show(box):
    print('将框（%d）：%s' % (len(box), '、'.join(box)))
    order = sorted(box, key=lambda x: -F[x]['total'])
    top2 = sum(F[x]['total'] for x in order[:2]) / 2.0
    p50, p75, tag = frame_verdict(top2)
    print('框强度 前二均分 %.2f ｜ 全局中位 %.2f ｜ %s' % (top2, p50, tag))
    print()

    r14 = best_for(box, '14')
    r23 = best_for(box, '23')
    if not r14 or not r23:
        print('  （将框不足两人）')
        return

    picks = sorted([r14, r23], key=lambda t: -t[0]['score'])
    same = set(picks[0][1:]) == set(picks[1][1:])
    if same:
        e14 = evaluate(picks[0][1], picks[0][2], '14')
        e23 = evaluate(picks[0][1], picks[0][2], '23')
        print('★ 同一对两种坐法都成立：')
        print('    抽到 1/4：%s 坐1、%s 坐4   组合分 %.2f'
              % (e14['order'][0], e14['order'][1], e14['score']))
        print('    抽到 2/3：%s 坐2、%s 坐3   组合分 %.2f'
              % (e23['order'][0], e23['order'][1], e23['score']))
    else:
        for ev, x, y in picks:
            print('★ ' + brief(ev))
    print()

    ev = picks[0][0]
    print('   座位分 %.2f ｜ 联动 +%.2f ｜ 互补 %+.2f ｜ 前提 -%.2f'
          % (ev['seat'], ev['cross'], ev['comp'], ev['pen']))
    for h in ev['hits']:
        print('     联动：%s（%s）→ %s 的（%s）  %.1f 分  [%s]'
              % (h['src'], h['ev'], h['dst'], h['ev2'], h['w'], h['note']))
    if not ev['hits']:
        print('     联动：无——纯靠单体强度相加')
    print()

    chosen = set()
    for ev2, x, y in picks:
        chosen.update((x, y))
    print('   完整将框（总分 / 位1·位2·位3·位4）：')
    for x in order:
        g = F[x]
        print('     %-7s %5.2f    %.1f·%.1f·%.1f·%.1f  C%.1f S%.1f A%.1f K%.1f%s'
              % (x, g['total'], g['p1'], g['p2'], g['p3'], g['p4'],
                 g['off'], g['surv'], g['supp'], g['ctrl'],
                 '  ← 选' if x in chosen else ''))
    gapped = [x for x in order if F[x]['gap']]
    if gapped:
        print('   缺前提：' + '；'.join('%s（%s）' % (x, F[x]['gap']) for x in gapped))
    print('=' * 76)


if __name__ == '__main__':
    F = load_scores()
    LK = load_links()
    RAW = load_raw()
    args = sys.argv[1:]
    if args and args[0] == '--all':
        random.seed(1)
        pool = list(F.keys())
        stat = {'强框': 0, '好框': 0, '平框': 0, '弱框': 0}
        for _ in range(200):
            box = random.sample(pool, 10)
            o = sorted(box, key=lambda x: -F[x]['total'])
            _, _, tag = frame_verdict(sum(F[x]['total'] for x in o[:2]) / 2.0)
            stat[tag[:2]] = stat.get(tag[:2], 0) + 1
        print(stat)
    elif args:
        show([n for n in args if n in F])
    else:
        random.seed(20261209)
        pool = list(F.keys())
        for _ in range(5):
            show(random.sample(pool, 10))
