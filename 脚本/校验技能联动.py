# -*- coding: utf-8 -*-
"""技能级联动的实现校验：覆盖率 + 人工金标准召回 + 全局分布。

注意它能证明什么、不能证明什么：
  - 能证明：词条解析是否把技能描述读成了正确的供给/需求；人工认得的联动能不能被自动算出；
  - 不能证明：联动在真实对局里是否提高胜率（那需要定向 A/B，见 输出报告/联动校验.md）。
用法：python -X utf8 脚本/校验技能联动.py
"""
import sys, os, json, itertools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from 技能联动 import load, pair_synergy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 人工金标准：整条链能在技能描述里指出来，才算金标准
GOLD = [
    ('张角', '甄姬', '鬼道改判 → 洛神判定'),
    ('界张角', '界甄姬', '同上（界版描述继承）'),
    ('华佗', '黄盖', '青囊令角色回血 → 苦肉自失体力'),
    ('华佗', '界黄盖', '同上（苦肉+诈降）'),
    ('刘备', '张飞', '仁德交给手牌 → 咆哮缺杀'),
    ('司马懿', '甄姬', '鬼才改判 → 洛神判定'),
    ('郭嘉', '张飞', '遗计交给牌 → 咆哮缺杀'),
    ('太史慈', '刘备', '仁德交给牌 → 天义拼点'),
]

# 人工反例：机制上没有供给-需求关系
ANTI = [
    ('张飞', '甄姬'), ('华佗', '张角'), ('大乔', '张飞'), ('孙权', '张角'),
    ('许褚', '华佗'), ('典韦', '甄姬'), ('关羽', '小乔'), ('马超', '郭嘉'),
    ('周瑜', '张飞'), ('赵云', '华佗'), ('黄忠', '司马懿'), ('许褚', '孙权'),
    # 2026-12-08 假阳性回归：覆海（强命+自摸，无跨角色供给）、冯河（自保费用被当给牌）
    ('神孙策', '界黄盖'), ('神孙策', '关羽'), ('神孙策', '张飞'),
    ('神孙策', '周瑜'), ('神孙策', '界甄姬'), ('神孙策', '大乔'),
]


def auc(pos, neg):
    if not pos or not neg:
        return float('nan')
    win = sum(1.0 if a > b else 0.5 if a == b else 0.0 for a in pos for b in neg)
    return win / (len(pos) * len(neg))


def main():
    pool = load()
    names = sorted(pool)

    # 1) 覆盖率
    empty = [n for n, g in pool.items() if not any(s['sup'] or s['dem'] for s in g['skills'])]
    has_dem = [n for n, g in pool.items() if any(s['dem'] for s in g['skills'])]
    lines = []
    lines.append('# 技能级联动校验\n')
    lines.append('数据源：`输出报告/技能IR_353.json`（705 技能）。\n')
    lines.append('## 1. 覆盖率\n')
    lines.append('| 项 | 值 |')
    lines.append('|---|---:|')
    lines.append('| 武将总数 | %d |' % len(pool))
    lines.append('| 技能解析为空（无任何供给/需求键） | %d |' % len(empty))
    lines.append('| 至少有一个「需求键」（能当联动接收方） | %d |' % len(has_dem))
    lines.append('')
    if empty:
        lines.append('解析为空：' + '、'.join(empty) + '\n')

    # 2) 金标准
    gold_scores, rows = [], []
    for a, b, why in GOLD:
        if a not in pool or b not in pool:
            rows.append((a, b, None, why, '缺将'))
            continue
        t, links = pair_synergy(pool[a], pool[b])
        gold_scores.append(t)
        rows.append((a, b, t, why, links[0][1] if links else '-'))
    anti_scores = []
    for a, b in ANTI:
        if a in pool and b in pool:
            t, _ = pair_synergy(pool[a], pool[b])
            anti_scores.append(t)

    lines.append('## 2. 金标准召回（人工标注 12 组）\n')
    lines.append('| 组合 | 联动分 | 首条证据 | 依据 |')
    lines.append('|---|---:|---|---|')
    for a, b, t, why, ev in rows:
        lines.append('| %s+%s | %s | %s | %s |' % (
            a, b, ('%.2f' % t) if t is not None else '-', ev, why))
    lines.append('')
    a_val = auc(gold_scores, anti_scores)
    lines.append('- 金标准组均值 **%.2f**，反例组均值 **%.2f**，分离度 AUC **%.3f**'
                 % (sum(gold_scores) / len(gold_scores), sum(anti_scores) / len(anti_scores), a_val))
    lines.append('- 说明：金标准由人工按技能描述标注，测的是「实现是否把机制读对」，'
                 '不是「联动是否提高胜率」。\n')

    # 3) 全局分布
    allp = []
    for a, b in itertools.combinations(names, 2):
        t, _ = pair_synergy(pool[a], pool[b])
        allp.append((t, a, b))
    allp.sort(reverse=True)
    n = len(allp)
    hot = sum(1 for t, _, _ in allp if t > 0.2)
    cold = sum(1 for t, _, _ in allp if t <= 0.05)
    lines.append('## 3. 全池分布（%d 对）\n' % n)
    lines.append('- 联动 > 0.2 的组合：%d 对（%.1f%%）' % (hot, 100.0 * hot / n))
    lines.append('- 几乎无联动（≤0.05）：%d 对（%.1f%%）' % (cold, 100.0 * cold / n))
    lines.append('- 这说明联动是稀疏的：大多数随机两将本来就没有机制关系。\n')
    lines.append('## 4. 全池联动前 15\n')
    lines.append('| 组合 | 联动分 | 首条证据 |')
    lines.append('|---|---:|---|')
    for t, a, b in allp[:15]:
        _, links = pair_synergy(pool[a], pool[b])
        ev = '【%s】×【%s】%s' % (links[0][2], links[0][3], links[0][1]) if links else '-'
        lines.append('| %s+%s | %.2f | %s |' % (a, b, t, ev))
    lines.append('')

    txt = '\n'.join(lines)
    out = os.path.join(ROOT, '输出报告', '技能联动校验.md')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(txt)
    print(txt)
    print('已写入', out)


if __name__ == '__main__':
    main()