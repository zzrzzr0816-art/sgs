# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
ix = {c: h.index(c) for c in ['成型回合', '发育系数', '机制评分', '发育后强度', '定位', '核心机制']}
for r in b:
    if r[0] == '志孙权':
        r[ix['成型回合']] = '1-2'
        r[ix['发育系数']] = '0.95'
        r[ix['机制评分']] = '7.5'
        r[ix['发育后强度']] = '%.2f' % (7.5 * 0.95)
        r[ix['定位']] = '装备流滚雪球/多刀'
        r[ix['核心机制']] = ('摸牌阶段多摸1张，获得点数10~J的牌（牌堆10点、J点各4张共8张）；'
                         '非10~J的牌无次数限制且不计次数；'
                         '镇舷：出牌阶段限三次重铸（点数不重复），相邻点数可移动场上牌或加出杀次数；'
                         '犁海：结束阶段装备全场最多则区间上限+1（J→Q）、摸牌+1、弃牌阶段变摸牌阶段。'
                         '成型后每回合双摸牌（4+2张），靠重铸持续换出非区间牌维持多刀')
        break
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows([h] + b)
print('强度 = 7.5 x 0.95 = %.2f' % (7.5 * 0.95))
