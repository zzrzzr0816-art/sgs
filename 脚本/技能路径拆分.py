# -*- coding: utf-8 -*-
import json, re
from collections import Counter

ir = json.load(open('规则资产/技能IR_结构化.json', encoding='utf-8'))

P_COST = [
    (r'弃置?([一二三四五12345Xx])张', 'discard'),
    (r'失去([一二三四五12345Xx])点体力', 'hplose'),
    (r'减([一二三四五12345Xx])点体力上限', 'maxhp'),
    (r'交给', 'give'),
    (r'翻面', 'flip'),
]
CN = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5}

def num(s):
    if s in CN:
        return CN[s]
    try:
        return int(s)
    except Exception:
        return 'X'

def split_paths(it):
    paths = []
    raw = it.get('raw') or ''
    opts = it.get('options') or []
    if len(opts) >= 2:
        for o in opts:
            paths.append({'raw': o.get('raw') or '', 'cond': o.get('condition') or [],
                          'effects': o.get('effects') or [], 'kind': 'option'})
    if it.get('effects'):
        paths.append({'raw': raw, 'cond': it.get('condition') or [],
                      'effects': it['effects'], 'kind': 'top'})
    if not paths:
        for seg in re.split(r'[。；]', raw):
            seg = seg.strip()
            if len(seg) >= 4:
                paths.append({'raw': seg, 'cond': [], 'effects': [], 'kind': 'split'})
    return paths

out = []
stat = Counter()
for it in ir:
    ps = split_paths(it)
    stat['技能'] += 1
    stat['路径'] += len(ps)
    for i, p in enumerate(ps, 1):
        txt = (p['raw'] or '') + ' ' + ' '.join((e.get('text') or '') for e in p['effects'])
        cost = []
        for pat, name in P_COST:
            m = re.search(pat, txt)
            if m:
                cost.append({'type': name, 'n': num(m.group(1)) if m.groups() else 1})
        limit = 'once'
        if '无次数限制' in (it.get('limit') or {}).get('matched', '') or '无次数' in txt:
            limit = 'unlimited'
        elif '限一次' in txt:
            limit = 'once_turn'
        elif '每轮' in txt:
            limit = 'once_round'
        elif '限定技' in (it.get('raw') or ''):
            limit = 'once_game'
        out.append({'general': it['general'], 'pack': it['pack'], 'skill': it['skill'],
                    'path': '%s-%d' % (it['skill'], i), 'kind': it.get('kind'),
                    'timing': (it.get('timing') or {}).get('event'),
                    'duration': it.get('duration'),
                    'limit': limit, 'cond': p['cond'], 'cost': cost,
                    'effects': [e.get('type') for e in p['effects']],
                    'raw': (p['raw'] or '')[:180], 'cov': (it.get('parse') or {}).get('coverage')})
        stat['有消耗的路径'] += 1 if cost else 0

json.dump(out, open('规则资产/技能路径.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('技能 %d ｜ 路径 %d ｜ 均 %.2f 条/技能 ｜ 带消耗 %d' % (
    stat['技能'], stat['路径'], stat['路径'] / stat['技能'], stat['有消耗的路径']))
print('limit 分布:', Counter(p['limit'] for p in out))
print('effects 为空:', sum(1 for p in out if not p['effects']))
for n in ['谋张飞', '极孙尚香', '志孙权', '谋周瑜', '志伏皇后']:
    print('\n===', n)
    for p in out:
        if p['general'] == n:
            print(' %-10s [%s] %s 消耗%s 效果%s' % (p['path'], p['limit'], (p['raw'] or '')[:52], p['cost'], p['effects']))
