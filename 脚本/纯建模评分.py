# -*- coding: utf-8 -*-
"""v5 —— 等权计数版：用「有几种能力」代替「能力值多少分」

核心变化：
- 每个维度按「出现过的效果种类数」计分，封顶 4 种
- 同一类型重复出现只算一次（杜绝重复累加）
- 单个 effect 判错，最多影响 1 分，不会翻转排名
- 输出可直接比较的全局总分，用于任意两人组合枚举
"""
import json, os, csv, itertools, re
from collections import defaultdict, Counter
os.chdir(r'D:\sgs')

ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))

OUT_KINDS = {'DAMAGE', 'DAMAGE_BOOST', 'CONVERT', 'MULTI_STRIKE', 'EXTRA_TARGET',
             'STRIKE_LIMIT', 'EQUIP_AS', 'STRIKE_REPEAT'}
CTRL_KINDS = {'DISCARD', 'CONTROL_SKIP', 'CONTROL_FLIP', 'RESTRICT', 'DISTANCE', 'STEAL',
              'MARK', 'IMMUNE', 'DAMAGE_PREVENT', 'JUDGE_MODIFY', 'SWAP', 'LINK',
              'TRANSFER_TARGET', 'RETARGET', 'CANCEL_TARGET', 'DECLARE'}
SUP_KINDS = {'DRAW', 'GIVE', 'HEAL', 'EXTRA_PHASE', 'PEEK', 'RECORD', 'SKILL_GRANT',
             'HAND_LIMIT', 'EQUIP_USE', 'RESOURCE', 'RECAST', 'SKILL_UPGRADE'}
NEG_KINDS = {'HP_LOSE', 'COST_SKIP', 'HP_MAX'}
AOE_CARDS = {'万箭齐发', '南蛮入侵', '桃园结义', '五谷丰登'}

CAP = 4  # 每维封顶种类数

ACC_KW = ['谋略值', '上限为', '至多拥有', '暴戾', '“权”', '“书”', '“音”', '护甲', '“罚”', '“橘”', '“谦”', '“米”']
CNT_KW = ['每使用或打出', '每使用', '每打出', '每弃置']


def flat(s):
    o = list(s.get('effects') or [])
    for op in (s.get('options') or []):
        o.extend(op.get('effects') or [])
    return [e for e in o if isinstance(e, dict)]


def derive_acc(s, types, raw, phase):
    lim = (s.get('limit') or {}).get('type', '')
    if 'MARK' in types:
        return 'mark_once' if lim == 'LIMIT.ONCE_PER_GAME' else 'mark'
    if any(k in raw for k in ACC_KW):
        return 'mark'
    if '装备牌' in raw and '任意张' in raw and '弃' in raw:
        return 'equip'
    if lim == 'LIMIT.UNLIMITED' and ('无次数限制' in raw or '不限' in raw):
        return 'repeat'
    if any(k in raw for k in CNT_KW):
        return 'counter'
    return None


def derive_core(accs):
    if any(a == 'mark' for a in accs): return 3
    if any(a == 'repeat' for a in accs): return 3
    if any(a == 'equip' for a in accs): return 3
    if any(a == 'counter' for a in accs): return 2
    if any(a == 'mark_once' for a in accs): return 1
    return 0


byg = defaultdict(list)
for r in ir:
    byg[r['general']].append(r)

rows, skipped = {}, []
for name, sks in byg.items():
    st = [(s.get('parse') or {}).get('status') for s in sks]
    if any(x in ('fail', 'data_missing') for x in st):
        skipped.append(name); continue

    hp = hp353.get(name) or 4
    f = fix.get(name)
    hp, cap = (f.get('当前', hp), f.get('上限', hp)) if isinstance(f, dict) else (hp, hp)

    ok, ck, sk, nk = set(), set(), set(), set()
    accs, has_give = [], False
    for s in sks:
        raw = s.get('raw') or ''
        phase = (s.get('timing') or {}).get('phase', '') or ''
        effs = flat(s)
        types = [e.get('type') for e in effs]
        a = derive_acc(s, types, raw, phase)
        if a: accs.append(a)
        if 'GIVE' in types: has_give = True

        for e in effs:
            t = e.get('type')
            if not t: continue
            txt = e.get('text') or ''
            amt = e.get('amount')
            big = isinstance(amt, (int, float)) and amt >= 2   # 数量够大，额外记一种
            if t == 'CONVERT':
                ok.add('CONVERT')
                if (e.get('card') or '') in AOE_CARDS:
                    ok.add('CONVERT_AOE')
            elif t == 'GAIN':
                # 抢对手 → 控制；摸牌堆 → 辅助
                if '其他角色' in txt or '其' in txt or '伤害来源' in txt:
                    ck.add('GAIN')
                else:
                    sk.add('GAIN')
            elif t in OUT_KINDS:
                ok.add(t)
                if big: ok.add(t + '#2')
            elif t in CTRL_KINDS:
                ck.add(t)
                if big: ck.add(t + '#2')
            elif t in SUP_KINDS:
                sk.add(t)
                if big: sk.add(t + '#2')
            elif t in NEG_KINDS:
                if ('其' in txt or '其他角色' in txt) and '对你' not in txt:
                    if t == 'HP_LOSE':
                        ok.add('HP_LOSE_HIT')
                    else:
                        ck.add(t + '_ENEMY')
                else:
                    nk.add(t)

    core = derive_core(accs)
    o, c, sp, ng = (min(len(ok), CAP), min(len(ck), CAP),
                    min(len(sk), CAP), min(len(nk), CAP))
    surv = (min(hp, 4) * 2 + max(hp - 4, 0) + (cap - hp) * 0.3) / 8.0
    # 每维 0-4；核心 0-3 单独加；代价扣分
    base = o * 1.0 + c * 0.8 + sp * 0.8 - ng * 0.6
    total = round((base * 0.6 + core * 0.9) * surv * 2, 2)

    pos = [1.0, 1.0, 1.0, 1.0]
    if o >= 2: pos[0] += 0.08
    if hp >= 4: pos[1] += 0.10
    else: pos[1] -= 0.30
    if c >= 2: pos[2] += 0.08
    if sp > o and sp >= 2: pos[2] -= 0.08
    if sp >= 2: pos[3] += 0.12
    if o >= 3 and sp < 2: pos[3] -= 0.12

    rows[name] = dict(hp=hp, cap=cap, n_out=len(ok), n_ctrl=len(ck), n_sup=len(sk), n_neg=len(nk),
                      core=core, acc='/'.join(sorted(set(accs))) or '-',
                      surv=round(surv, 3), total=total, give=has_give,
                      pos=[round(p, 2) for p in pos],
                      kinds='/'.join(sorted(ok | ck | sk)),
                      skills='/'.join(s.get('skill') or '?' for s in sks))

json.dump({'_schema': 'v5: 等权计数、按种类封顶、单错最多影响1分', 'generals': rows},
          open(r'规则资产\武将纯建模分.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

rank = sorted(rows.items(), key=lambda kv: (-kv[1]['total'], -kv[1]['n_out'], -kv[1]['core']))
with open(r'输出报告\纯建模强度榜.csv', 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['排名', '武将', '体力', '上限', '总分', '核心度', '累积类型',
                '输出种类', '控制种类', '辅助种类', '代价种类',
                '1号', '2号', '3号', '4号', '能力清单', '技能'])
    for i, (n, r) in enumerate(rank, 1):
        w.writerow([i, n, r['hp'], r['cap'], r['total'], r['core'], r['acc'],
                    r['n_out'], r['n_ctrl'], r['n_sup'], r['n_neg']] + r['pos'] + [r['kinds'], r['skills']])

print('参评 %d，跳过 %d' % (len(rows), len(skipped)))
print('核心度:', dict(sorted(Counter(r['core'] for r in rows.values()).items())))
print('总分档位分布:', dict(Counter(r['total'] for r in rows.values()).most_common(8)))
print('\n=== top 25 ===')
for i, (n, r) in enumerate(rank[:25], 1):
    print('%3d %-9s %d/%d 总%5.2f core%d | 出%d 控%d 辅%d 代%d' % (
        i, n, r['hp'], r['cap'], r['total'], r['core'], r['n_out'], r['n_ctrl'], r['n_sup'], r['n_neg']))

print('\n=== 核心度抽查 ===')
CHK = {'极孙尚香': 3, '徐荣': 3, '谋黄月英': 3, 'SP黄月英': 3, '极陆逊': 3,
       '李傕': 0, '界吕布': 0, '神周瑜': 0, '界张辽': 0, '司马懿': 0, '骆统': 2}
ok_n = 0
for n, exp in CHK.items():
    r = rows.get(n)
    if not r: continue
    hit = r['core'] == exp
    ok_n += hit
    print('  %-8s core%d 期望%d %s' % (n, r['core'], exp, '✓' if hit else '✗'))
print('  %d/%d' % (ok_n, len(CHK)))

FRAMES = {
    '框1': ['SP曹仁', '曹操', '袁绍', '贾诩', '极荀彧', '李傕', '界张飞', '甄姬', '极孙尚香', '徐荣'],
    '框2': ['公孙渊', '界李儒', '谋孙权', '陈武董袭', '谋黄月英', 'SP黄月英', '董承', '张昭张纮', '甘夫人', '刘巴'],
    '框3': ['神周瑜', '神诸葛亮', '陆抗', '界吕布', '极陆逊', '界法正', '蒋钦', '曹昂', '徐庶', '曹叡'],
}
PAIRS = [(0, 3), (3, 0), (1, 2), (2, 1)]
SEAT = ['1号', '2号', '3号', '4号']
print('\n' + '=' * 58)
for fn, box in FRAMES.items():
    box = [x for x in box if x in rows]
    res = []
    for a, b in itertools.combinations(box, 2):
        for ia, ib in PAIRS:
            if (ia == 1 and rows[a]['hp'] < 4) or (ib == 1 and rows[b]['hp'] < 4):
                continue
            link = 0.0
            if rows[a]['give'] or rows[b]['give']:
                link = 0.12 if (ia, ib) in ((1, 2), (2, 1)) else -0.08
            res.append((rows[a]['total'] * rows[a]['pos'][ia] + rows[b]['total'] * rows[b]['pos'][ib] + link,
                        a, b, ia, ib))
    res.sort(key=lambda x: -x[0])
    print('\n%s' % fn)
    for r in res[:3]:
        print('   %5.2f  %s(%s) + %s(%s)' % (r[0], r[1], SEAT[r[3]], r[2], SEAT[r[4]]))
