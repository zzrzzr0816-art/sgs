# -*- coding: utf-8 -*-
import csv, os, collections
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
iA, iC, iM, iN, iO, iP = h.index('适配座次'), h.index('克制与怕'), h.index('最佳搭档'), h.index('对局攻略'), h.index('公式化打法'), h.index('关键牌占比')

def stat(name, i):
    lens = [len(r[i]) for r in b]
    print('%-8s 平均%5.1f字  最短%3d  最长%4d  <25字:%3d  <40字:%3d' % (name, sum(lens)/len(lens), min(lens), max(lens), sum(1 for x in lens if x < 25), sum(1 for x in lens if x < 40)))

stat('适配座次', iA); stat('最佳搭档', iC); stat('克制与怕', iM); stat('对局攻略', iO); stat('公式化打法', iP)

print('\n--- 模板词频 ---')
for w in ['怕快攻', '任意', '成型3-5回合', '太慢']:
    n = sum(1 for r in b if w in r[iM] or w in r[iA])
    print('%s: %d 人' % (w, n))

print('\n--- 按档统计攻略平均字数 ---')
for t in ['T1', 'T2', 'T3']:
    g = [r for r in b if r[1] == t]
    print('%s %3d人  攻略均%5.1f字  打法均%5.1f字  怕均%5.1f字' % (t, len(g), sum(len(x[iO]) for x in g)/len(g), sum(len(x[iP]) for x in g)/len(g), sum(len(x[iM]) for x in g)/len(g)))

print('\n--- 精确定位：攻略<30字的行区间 ---')
idx = [i for i, r in enumerate(b) if len(r[iO]) < 30]
print('共 %d 行，行号范围 %s ~ %s' % (len(idx), (idx[0]+2 if idx else 0), (idx[-1]+2 if idx else 0)))
runs = []
s = idx[0]
for a, c in zip(idx, idx[1:]):
    if c != a + 1:
        runs.append((s, a)); s = c
runs.append((s, idx[-1]))
for x, y in runs:
    print('  行 %d~%d（%d人）: %s ... %s' % (x+2, y+2, y-x+1, b[x][2], b[y][2]))
