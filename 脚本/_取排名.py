# -*- coding: utf-8 -*-
import csv

a = {r['武将']: r for r in csv.DictReader(open(r'输出报告\2v2_强度_353.csv', encoding='utf-8-sig'))}
b = {r['武将']: r for r in csv.DictReader(open(r'输出报告\2v2_强度_353_位置模型.csv', encoding='utf-8-sig'))}
for n in ['谋诸葛亮', '志孙权', '志曹操', '神吕布', '庞德公', '司马昭', '极赵云', '徐荣', '关索', '极孙策', '谋夏侯渊']:
    print(n, '计分项#', a[n]['排名'], a[n]['单将分'], ' 位置模型#', b[n]['排名'], b[n]['单将分'])
