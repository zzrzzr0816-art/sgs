# -*- coding: utf-8 -*-
"""
版本序回归测试（2026-12-12 口径修正）
====================================
用户口径：同系列武将不要求「标 < 界 < 极 < 谋」全序。
硬约束只有：
    标 < 界
    界 < 极
    界 < 谋
极 / 谋 各有优劣，**一般极 > 谋**，但不是硬规则；这里只报“反向（谋>极）”的
数量与明细，不作为失败。

拿它当回归测试，而不是拿分数解释分数——硬约束出现违反，说明某条通用规则
把机制读错了（方向、归属、次数、条件），是 bug，不是“这个武将就这样”。

例外白名单只放「机制被整体重写、不是简单加强」的版本对，且必须写明理由。

用法：
  python -X utf8 脚本\校验_版本序.py           只看统计
  python -X utf8 脚本\校验_版本序.py -v        看全部违反明细
"""
import csv
import io
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
ROOT = Path(r'D:\sgs')

PREFIX = ['谋', '极', '界', '神', '星', 'SP']
RANK = {'标': 0, '界': 1, '极': 2, '谋': 3}
HARD_PAIRS = [('标', '界'), ('界', '极'), ('界', '谋')]

# 机制整体重写、版本间不可比（不是加强关系）。每条必须写清楚为什么。
WHITELIST = {
    # 极/谋 = 另一套机制（谋略值、焚离），和标的「英姿+反间」不是同一套技能
    ('周瑜', '极', '谋'),
    ('周瑜', '标', '极'),
    # 神将走独立设计（琴音/业炎），不与标界极谋构成加强链
    ('周瑜', '谋', '神'),
    ('吕布', '谋', '神'),
    ('吕布', '极', '神'),
    ('关羽', '极', 'SP'),
    ('关羽', 'SP', '神'),
    ('孙尚香', '谋', 'SP'),
    ('赵云', '谋', 'SP'),
    ('赵云', 'SP', '神'),
    ('赵云', '极', '谋'),
    ('太史慈', '神', 'SP'),
    ('徐晃', '谋', '星'),
    ('魏延', '界', '星'),
    ('黄忠', '星', '谋'),
}

rows = list(csv.DictReader(open(ROOT / '输出报告' / 'IR计分_武将.csv', encoding='utf-8-sig')))
SC = {r['武将']: float(r['总分']) for r in rows}


def split_name(n):
    for p in PREFIX:
        if n.startswith(p) and len(n) > len(p) + 1:
            return p, n[len(p):]
    return '标', n


groups = defaultdict(dict)
for n, v in SC.items():
    ver, base = split_name(n)
    if ver in RANK:
        groups[base][ver] = v

bad, pairs = [], 0
soft, soft_pairs = [], 0
for base, d in groups.items():
    for v1, v2 in HARD_PAIRS:
        if v1 not in d or v2 not in d:
            continue
        if (base, v1, v2) in WHITELIST:
            continue
        pairs += 1
        if d[v1] > d[v2]:
            bad.append((base, v1, d[v1], v2, d[v2]))
    if '极' in d and '谋' in d:
        soft_pairs += 1
        if d['极'] < d['谋']:
            soft.append((base, d['极'], d['谋']))

print('硬约束（标<界、界<极、界<谋）：版本对 %d（已排除白名单）｜ 违反 %d ｜ 违反率 %.1f%%'
      % (pairs, len(bad), 100.0 * len(bad) / max(1, pairs)))
print('软倾向（一般极>谋）：极/谋 对 %d ｜ 反向（谋>极） %d ｜ %.1f%%'
      % (soft_pairs, len(soft), 100.0 * len(soft) / max(1, soft_pairs)))
bad.sort(key=lambda t: t[4] - t[2])
if '-v' in sys.argv:
    for b, v1, s1, v2, s2 in bad:
        print('  %-8s %s %5.2f  >  %s %5.2f   %+.2f' % (b, v1, s1, v2, s2, s2 - s1))
    print('  --- 极/谋 反向（只报倾向） ---')
    soft.sort(key=lambda t: t[1] - t[2])
    for b, s1, s2 in soft:
        print('  %-8s 极 %5.2f  <  谋 %5.2f' % (b, s1, s2))
else:
    print()
    print('硬约束最严重 12 条：')
    for b, v1, s1, v2, s2 in bad[:12]:
        print('  %-8s %s %5.2f  >  %s %5.2f   %+.2f' % (b, v1, s1, v2, s2, s2 - s1))
