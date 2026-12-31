# -*- coding: utf-8 -*-
import csv, json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))
a = ir if isinstance(ir, list) else ir.get('generals', ir)
HP = {x['name']: x.get('hp') for x in a if isinstance(x, dict)}
W = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
rows = list(csv.reader(open(r'输出报告\逐将解析_全表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
iN, iH = h.index('武将'), h.index('体力')
bad = []
for r in b:
    n = r[iN]
    if n in HP and HP[n] is not None:
        cur = int(r[iH])
        if cur != int(HP[n]):
            w = W.get(n, {})
            bad.append((n, cur, int(HP[n]), w.get('当前', '-'), w.get('上限', '-')))
print('表内体力 与 技能IR_353 不一致：%d / %d 人' % (len(bad), len(b)))
print('%-10s %6s %6s %8s %6s' % ('武将', '表里', 'IR', '修正表当前', '修正表上限'))
for n, c, t, wc, wu in bad:
    print('%-10s %6d %6d %8s %6s' % (n, c, t, wc, wu))
