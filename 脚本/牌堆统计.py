# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
d = json.load(open(r'卡牌数据\golden_2v2.json', encoding='utf-8'))
cards = d['cards']
total = d['total_cards']
print('总牌数', total, ' 种类', len(cards))
print('花色', d['suit_counts'])
print('类别', d['category_counts'])
print()
print('%-12s %-8s %5s %7s  %s' % ('牌名', '类别', '数量', '占比', '花色'))
rows = []
for c in sorted(cards, key=lambda x: (-x['quantity'], x['card_type'])):
    n, t, q = c['display_name'], c['card_type'], c['quantity']
    pct = 100.0 * q / total
    sc = ''.join('%s%d' % (k[0].upper(), v) for k, v in c['suit_counts'].items() if v)
    rows.append((n, t, q, round(pct, 2)))
    print('%-12s %-8s %5d %6.2f%%  %s' % (n, t, q, pct, sc))

json.dump({'_source': '卡牌数据/golden_2v2.json', 'total': total,
           'cards': [{'name': n, 'type': t, 'count': q, 'pct': p} for n, t, q, p in rows]},
          open(r'规则资产\牌堆构成.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

# 关键牌汇总
print('\n=== 关键组 ===')
G = {
    '杀(全部)': lambda n: '杀' in n and '闪' not in n,
    '闪': lambda n: n == '闪',
    '桃': lambda n: n == '桃',
    '酒': lambda n: n == '酒',
    '无懈可击': lambda n: '无懈' in n,
    '锦囊(全部)': lambda n: t == '锦囊牌',
}
for label, f in G.items():
    cnt = sum(c['quantity'] for c in cards if f(c['display_name']))
    print('  %-10s %3d 张  %.2f%%' % (label, cnt, 100.0 * cnt / total))
