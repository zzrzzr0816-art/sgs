# -*- coding: utf-8 -*-
import csv, os, collections
os.chdir(r'D:\sgs')
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
head, body = rows[0], [r for r in rows[1:] if r]
ji = head.index('关键牌')
bad = [r for r in body if any(k in r[ji] for k in ('46张', '28.8', '27张', '16.9', '70张', '43.8', '50张', '31.25'))]
print('关键牌列含旧数字 %d 行：' % len(bad))
for r in bad[:20]:
    print('  %s | %s' % (r[0], r[ji]))
fix = {'46张/28.8%': '44张/27.5%', '70张/43.8%': '68张/42.5%', '27张/16.9%': '25张/15.6%',
       '46张': '44张', '28.8%': '27.5%', '43.8%': '42.5%', '16.9%': '15.6%', '27张': '25张'}
n = 0
for r in body:
    v = r[ji]
    nv = v
    for a, b in fix.items():
        nv = nv.replace(a, b)
    if nv != v:
        r[ji] = nv
        n += 1
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh); w.writerow(head); w.writerows(body)
print('修正 %d 行' % n)
