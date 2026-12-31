# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], rows[1:]
i = {c: k for k, c in enumerate(h)}
for nm in ['志孙权', '神周瑜', '徐荣', '谋吕布', '袁绍', '谋张辽', '界魏延']:
    for r in b:
        if r[2] == nm:
            print('%s 名次%s %s 五维 %s/%s/%s/%s/%s 分%s 系数%s 发育后%s' % (
                nm, r[0], r[1], r[i['输出']], r[i['生存']], r[i['过牌']], r[i['控制']], r[i['协同']],
                r[i['机制评分']], r[i['发育系数']], r[i['发育后强度']]))
scores = sorted(set(r[i['发育后强度']] for r in b), key=lambda x: -float(x))
print('档位数 %d  最高 %s  最低 %s' % (len(scores), scores[0], scores[-1]))
print('前10：', ' '.join('%s%s' % (r[2], r[i['发育后强度']]) for r in b[:10]))
from collections import Counter
c = Counter(r[i['发育后强度']] for r in b)
print('并列最多：', c.most_common(3))
