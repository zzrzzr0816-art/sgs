# -*- coding: utf-8 -*-
"""2v2 选将求解器：给定本队 10 个框，精确枚举 10*9*2 + x*9*2 个候选取最优。

选将规则（按实际对局）：
  每位置 5 框，同队共享 -> 本队 10 框
  每框可刷新 1 次，刷掉的不再可选
  双方各 10 框

组合分 = 单将分A + 单将分B + 契合度，数据直接读 2v2 组合表。

用法：
  python -X utf8 脚本\2v2选将.py 谋诸葛亮 志孙权 极赵云 极孙策 神吕布 郭嘉 刘备 关羽 界甄姬 庞德公
  python -X utf8 脚本\2v2选将.py --source 计分项 --refresh 1 谋诸葛亮 ...

输出：
  锁定建议（断层强将）
  最优组合 / 备选
  每个框的刷新期望收益（精确到全池期望）
  评估空间计数：10*9*2 + x*9*2
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '输出报告'
CFG = json.loads((ROOT / '规则资产' / '2v2_评分参数.json').read_text(encoding='utf-8'))

# 持有档 -> 出场权重（与 2v2_评分参数.json 的 获取难度 对应）
TIER_W = {'极低': 0.30, '低': 0.45, '中': 0.65, '高': 0.85, '极高': 1.00}
TOP_LOCK = 5          # 断层将数量
LOCK_GAP = 1.5        # 与框内第二名的分差达到该值即锁


def load(source='计分项'):
    suf = '' if source == '计分项' else '_位置模型'
    rows = list(csv.DictReader(open(REPORT / f'2v2_强度_353{suf}.csv', encoding='utf-8-sig')))
    names = [r['武将'] for r in rows]
    idx = {n: i for i, n in enumerate(names)}
    s = np.array([float(r['单将分']) for r in rows])
    tier = {r['武将']: r['持有档'] for r in rows}
    G = len(names)
    V = np.zeros((G, G))
    for r in csv.DictReader(open(REPORT / f'2v2_组合_353x353{suf}.csv', encoding='utf-8-sig')):
        i, j = idx[r['武将A']], idx[r['武将B']]
        V[i, j] = V[j, i] = float(r['组合分'])
    w = np.array([TIER_W.get(tier[n], 0.65) for n in names])
    w = w / w.sum()
    return names, idx, s, V, w, tier


def pair_table(boxes, V):
    b = len(boxes)
    P = V[np.ix_(boxes, boxes)].astype(float)
    np.fill_diagonal(P, -1e9)
    return P


def solve(boxes, names, idx, s, V, w, x_refresh=1):
    b = len(boxes)
    P = pair_table(boxes, V)
    flat = P.argmax()
    i, j = divmod(int(flat), b)
    best = float(P[i, j])

    # 排序后的组合
    pairs = []
    for a in range(b):
        for c in range(b):
            if a < c:
                pairs.append((float(P[a, c]), a, c))
    pairs.sort(reverse=True)

    # 断层将：单将分前 5
    cut = np.sort(s)[::-1][min(TOP_LOCK, len(s)) - 1]
    top5 = set(np.where(s >= cut)[0].tolist())

    # 锁定：框内出现断层将
    s_box = s[boxes]
    order = np.argsort(-s_box)
    lock_note = None
    stars = [boxes[k] for k in order if boxes[k] in top5]
    if stars:
        lock_note = '框内有断层将：' + '、'.join(f'{names[k]}({s[k]:.2f})' for k in stars) + ' → 优先锁定'
    elif s_box[order[0]] - s_box[order[1]] >= LOCK_GAP:
        lock_note = f'{names[boxes[order[0]]]}({s_box[order[0]]:.2f}) 领先框内第二 {s_box[order[0]] - s_box[order[1]]:.2f} 分，直接锁'

    # 刷新期望：每个框替换为全池任意将后的最优值期望
    cand_pool = np.ones(len(names), bool)
    cand_pool[boxes] = False
    pool = np.where(cand_pool)[0]
    pw = w[pool] / w[pool].sum()
    refresh = []
    for a in range(b):
        others = [q for q in range(b) if q != a]
        best_others = max((float(P[u, v]) for u in others for v in others if u < v), default=-1e9)
        vals = V[np.ix_(pool, [boxes[q] for q in others])].max(axis=1)
        got = np.maximum(best_others, vals)
        exp = float((pw * got).sum())
        refresh.append((exp - best, a, exp))
    refresh.sort(reverse=True)

    return {
        'best': best, 'best_pair': (i, j), 'pairs': pairs,
        'lock': lock_note, 'refresh': refresh[:x_refresh],
        'refresh_all': refresh,
    }


def main():
    args = [a for a in sys.argv[1:]]
    source = '计分项'
    if '--source' in args:
        k = args.index('--source')
        source = args[k + 1]
        del args[k:k + 2]
    x_refresh = 1
    if '--refresh' in args:
        k = args.index('--refresh')
        x_refresh = int(args[k + 1])
        del args[k:k + 2]
    names, idx, s, V, w, tier = load(source)

    unknown = [a for a in args if a not in idx]
    if unknown:
        print('不认识的武将：' + '、'.join(unknown))
        print('提示：用 2v2_强度_353%s.csv 里的“武将”列原名' % ('' if source == '计分项' else '_位置模型'))
        return 2

    boxes = [idx[a] for a in args]
    b = len(boxes)
    if b < 2:
        print('至少给 2 个框')
        return 2

    r = solve(boxes, names, idx, s, V, w, x_refresh)
    order_all = np.argsort(-s)
    rk = np.empty(len(s), int)
    rk[order_all] = np.arange(1, len(s) + 1)
    print(f'== 2v2 选将（{b} 框 · 强度来源：{source}）==')
    print('框：' + '、'.join(f'{names[k]}({s[k]:.2f}){"★" if rk[k] <= TOP_LOCK else ""}' for k in boxes))
    print('断层将（单将分前 5）：' + '、'.join(f'{names[k]}({s[k]:.2f})' for k in order_all[:TOP_LOCK]))
    print()
    print(f'初始评估空间：{b}*{b - 1}*2 = {b * (b - 1) * 2}（含两个座位分配；对称去重 {b * (b - 1) // 2} 对）')
    if r['lock']:
        print(f'锁定：{r["lock"]}')
    print()

    print('最优组合：')
    for rank, (v, a, c) in enumerate(r['pairs'][:5], 1):
        print(f'  {rank}. {names[boxes[a]]} + {names[boxes[c]]}  {v:.2f}  '
              f'（{s[boxes[a]]:.2f}+{s[boxes[c]]:.2f}，契合 {v - s[boxes[a]] - s[boxes[c]]:+.2f}）')
    print()

    print(f'刷新建议（每刷 1 框新增 9*2 = 18 个候选；按全池期望算）')
    p_top = float(w[order_all[:TOP_LOCK]].sum())
    print(f'断层将池内权重合计 {p_top * 100:.1f}%；刷满 {b} 次至少命中一个的概率约 {1 - (1 - p_top) ** b:.0%}'
          f'（刷到就换掉最弱那框）')
    best_gain = r['refresh_all'][0][0] if r['refresh_all'] else 0.0
    for gain, a, exp in r['refresh_all']:
        cur = float(s[boxes[a]])
        mark = ''
        if exp > r['best'] + 0.15:
            mark = '  ← 建议刷'
        elif abs(gain) < 0.01:
            mark = '  ← 刷了也不变'
        print(f'  第 {a + 1:2d} 框 {names[boxes[a]]:<6s}({cur:5.2f}) → 期望 {exp:.2f}，增益 {gain:+.2f}{mark}')
    print()
    if best_gain > 0.15:
        print(f'结论：现在拿 {names[boxes[r["best_pair"][0]]]} + {names[boxes[r["best_pair"][1]]]} = {r["best"]:.2f}；'
              f'刷 1 次最好可到 {r["refresh_all"][0][2]:.2f}（{best_gain:+.2f}）')
    else:
        print(f'结论：现在拿 {names[boxes[r["best_pair"][0]]]} + {names[boxes[r["best_pair"][1]]]} = {r["best"]:.2f}，'
              f'刷新无正收益，不用刷')
    print()
    print(f'评估计数：初始 {b}*{b - 1}*2 = {b * (b - 1) * 2}，'
          f'每刷 1 次 +9*2 = 18，共 {x_refresh} 次刷新 → {b * (b - 1) * 2 + x_refresh * 18}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
