# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
head, body = rows[0], [r for r in rows[1:] if r]
ci = head.index('关键牌占比')
fix = {'南蛮=牌堆自带': '南蛮不在牌堆（技能自带）', '红黑各约半': '红牌 50% / 黑牌 50%', '约30%': '红杀 12.5% + 决斗 1.9%'}
for r in body:
    if r[ci] in fix:
        r[ci] = fix[r[ci]]
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh); w.writerow(head); w.writerows(body)

# 排序生成总表
body.sort(key=lambda r: (-float(r[12]), -float(r[11])))
n = len(body)
out = [['名次', '分档'] + head]
rank, prev = 0, None
for i, r in enumerate(body, 1):
    if r[12] != prev:
        rank, prev = i, r[12]
    pct = i / n
    tier = 'T1' if pct <= 0.15 else ('T2' if pct <= 0.55 else 'T3')
    out.append([str(rank), tier] + r)
with open(r'输出报告\逐将解析_总表.csv', 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows(out)
print('总表 %d 行 x %d 列' % (len(out) - 1, len(out[0])))
print('T1=%d T2=%d T3=%d' % (sum(1 for r in out[1:] if r[1] == 'T1'), sum(1 for r in out[1:] if r[1] == 'T2'), sum(1 for r in out[1:] if r[1] == 'T3')))
for r in out[1:16]:
    print('%s %s %s %s' % (r[0], r[1], r[2], r[14]))
