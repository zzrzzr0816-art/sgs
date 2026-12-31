# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
head, body = rows[0], [r for r in rows[1:] if r]
order = ['武将', '体力', '上限', '定位', '核心机制', '成型回合', '发育系数', '关键牌', '关键牌占比',
         '适配座次', '最佳搭档', '克制与怕', '对局攻略', '公式化打法', '机制评分', '发育后强度']
idx = [head.index(c) for c in order]
body = [[r[i] for i in idx] for r in body]
head = order
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh); w.writerow(head); w.writerows(body)

body.sort(key=lambda r: (-float(r[15]), -float(r[14])))
n = len(body)
out = [['名次', '分档'] + head]
rank, prev = 0, None
for i, r in enumerate(body, 1):
    if r[15] != prev:
        rank, prev = i, r[15]
    pct = i / n
    tier = 'T1' if pct <= 0.15 else ('T2' if pct <= 0.55 else 'T3')
    out.append([str(rank), tier] + r)
with open(r'输出报告\逐将解析_总表.csv', 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows(out)
print('总表 %d 行 x %d 列' % (len(out) - 1, len(out[0])))
print(' | '.join(out[0]))
