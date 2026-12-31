# -*- coding: utf-8 -*-
import csv, json, os
os.chdir(r'D:\sgs')
h = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))[0]
n = len(h)
col = lambda i: chr(65 + i) if i < 26 else 'A' + chr(65 + i - 26)
last = col(n - 1)
W = {'名次': 52, '分档': 52, '武将': 96, '体力': 48, '上限': 48, '定位': 96, '核心机制': 420,
     '成型回合': 72, '发育系数': 76, '关键牌': 180, '关键牌占比': 96, '适配座次': 260,
     '最佳搭档': 220, '克制与怕': 240, '对局攻略': 360, '公式化打法': 420,
     '机制评分': 76, '发育后强度': 84, '输出': 48, '生存': 48, '过牌': 48, '控制': 48, '协同': 48,
     '五维依据': 420}
spec = {
    'name': '逐将解析_全表',
    'cell_styles': [
        {'range': 'A1:%s1' % last, 'font_weight': 'bold', 'background_color': '#1E5BC6',
         'font_color': '#FFFFFF', 'horizontal_alignment': 'center', 'font_size': 10},
        {'range': 'A2:%s354' % last, 'border': {'style': 'solid', 'weight': 'thin', 'color': '#E5E5E5'},
         'font_size': 10, 'vertical_alignment': 'middle', 'word_wrap': 'auto-wrap'},
        {'range': 'A2:B354', 'horizontal_alignment': 'center'},
        {'range': 'D2:I354', 'horizontal_alignment': 'center'},
        {'range': 'Q2:W354', 'horizontal_alignment': 'center'},
    ],
    'row_sizes': [{'range': '1:1', 'size': 40}],
    'col_sizes': [{'range': '%s:%s' % (col(i), col(i)), 'size': W.get(k, 120)} for i, k in enumerate(h)],
    'freeze': {'rows': 1, 'cols': 3},
}
json.dump({'styles': [spec]}, open(r'临时文件\styles.json', 'w', encoding='utf-8'), ensure_ascii=False)
print('列数', n, '末列', last)
