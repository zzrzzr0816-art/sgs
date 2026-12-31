# -*- coding: utf-8 -*-
"""v2：读 amount、递归 options、放宽 core 判据。全部从 IR 推导，无人工填值。"""
import json, os, csv
from collections import defaultdict, Counter
os.chdir(r'D:\sgs')

ir = json.load(open(r'规则资产\技能IR_结构化.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))

byg = defaultdict(list)
for r in ir:
    byg[r['general']].append(r)

OUT = {'DAMAGE': 1.0, 'DAMAGE_BOOST': 0.5, 'STRIKE_LIMIT': 0.3, 'CONVERT': 0.4}
CTRL = {'DISCARD': 0.5, 'CONTROL_SKIP': 1.0, 'RESTRICT': 0.5, 'DISTANCE': 0.2, 'STEAL': 0.5}
SUP = {'DRAW': 0.3, 'GIVE': 0.3, 'HEAL': 0.5, 'EXTRA_PHASE': 1.0}
POOL_KW = ['标记', '谋略值', '上限为', '至多拥有', '暴戾', '“权”', '“书”', '“音”', '护甲', '“罚”']

def flat_effects(s):
    """主 effects + options 里的 effects，全部展开"""
    out = list(s.get('effects') or [])
    for opt in (s.get('options') or []):
        out.extend(opt.get('effects') or [])
    return [e for e in out if isinstance(e, dict)]

rows, dtl = {}, {}
for name, sks in byg.items():
    hp = hp353.get(name) or 4
    f = fix.get(name)
    if isinstance(f, dict):
        hp, cap = f.get('当前', hp), f.get('上限', hp)
    else:
        cap = hp

    out = ctrl = sup = 0.0
    core = 0
    events, flags = set(), set()

    for s in sks:
        lim = (s.get('limit') or {}).get('type', '')
        raw = s.get('raw') or ''
        ev = (s.get('timing') or {}).get('event', '')
        events.add(ev)
        effs = flat_effects(s)
        types = [e.get('type') for e in effs]

        for e in effs:
            t = e.get('type'); amt = e.get('amount')
            amt = float(amt) if isinstance(amt, (int, float)) else 1.0
            if amt == 0 and t in ('DAMAGE', 'DAMAGE_BOOST'):
                amt = 1.0  # "造成0-2点"这类区间伤害按期望1算
            if t in OUT:
                out += OUT[t] * (amt if t in ('DAMAGE', 'DAMAGE_BOOST') else 1.0)
            if t in CTRL:
                ctrl += CTRL[t] * (amt if t in ('DISCARD', 'STEAL') else 1.0)
            if t in SUP:
                sup += SUP[t] * (amt if t == 'DRAW' else 1.0)

        if ev == 'EVENT.DAMAGE_TAKEN':
            flags.add('take_dmg')
        if ev in ('EVENT.CARD_TARGETED', 'EVENT.TURN_END', 'EVENT.PHASE_END'):
            flags.add('offturn')

        has_pool = any(k in raw for k in POOL_KW)
        unlimited = lim in ('LIMIT.UNLIMITED', 'LIMIT.NONE')
        repeated = ('每回合' in raw) or ('每轮' in raw) or lim in ('LIMIT.ONCE_PER_TURN', 'LIMIT.ONCE_PER_ROUND', 'LIMIT.ONCE_PER_PHASE')
        mark_eff = any(t in ('MARK', 'RECORD') for t in types)
        draw_eff = any(t == 'DRAW' for t in types)
        gain_eff = any(t in ('GAIN', 'STEAL') for t in types)

        if lim == 'LIMIT.ONCE_PER_GAME':
            # 限定技：本身不累积
            if mark_eff and has_pool:
                core = max(core, 1)
        else:
            if has_pool and (mark_eff or ('上限' in raw)):
                core = max(core, 3)          # 有容器 + 有投放 = 真引擎
            elif mark_eff:
                core = max(core, 2)
            elif unlimited and draw_eff and ('锦囊' in raw or '牌时' in raw):
                core = max(core, 3)          # 无次数限制的过牌引擎
            elif unlimited and draw_eff:
                core = max(core, 2)
            elif repeated and (draw_eff or gain_eff) and has_pool:
                core = max(core, 2)
            elif repeated and gain_eff:
                core = max(core, 1)

    pos = [1.0, 1.0, 1.0, 1.0]
    if core <= 1 and out >= 0.4: pos[0] += 0.10
    if core >= 3: pos[0] -= 0.05
    if hp >= 4: pos[1] += 0.10
    else: pos[1] -= 0.30
    if 'take_dmg' in flags: pos[1] += 0.15
    if ctrl >= 0.5: pos[2] += 0.10
    if sup > out and sup >= 0.5: pos[2] -= 0.10
    if 'offturn' in flags: pos[3] += 0.15
    if sup >= 0.5: pos[3] += 0.15
    if out > sup and out >= 0.7: pos[3] -= 0.15
    if hp < 4: pos[3] -= 0.10

    rows[name] = {'hp': hp, 'cap': cap, 'core': core,
                  'out': round(out, 2), 'ctrl': round(ctrl, 2), 'sup': round(sup, 2),
                  'pos': [round(p, 2) for p in pos]}
    dtl[name] = '/'.join(s.get('skill') or '?' for s in sks)

json.dump({'_schema': 'auto v2: amount + options + wide core', 'generals': rows},
          open(r'规则资产\武将特征_自动.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

with open(r'输出报告\武将特征_自动.csv', 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['武将', '当前体力', '体力上限', '核心度', '输出', '控制', '辅助', '1号', '2号', '3号', '4号', '技能'])
    for n, r in sorted(rows.items(), key=lambda kv: (-kv[1]['core'], -kv[1]['out'])):
        w.writerow([n, r['hp'], r['cap'], r['core'], r['out'], r['ctrl'], r['sup']] + r['pos'] + [dtl[n]])

print('将数:', len(rows), ' 核心度分布:', dict(Counter(r['core'] for r in rows.values())))

CHECK = ['极孙尚香', '徐荣', '谋黄月英', 'SP黄月英', '极陆逊', '极荀彧', '李傕', '神周瑜', '界吕布', '公孙渊', '界李儒', '谋孙权']
print('\n--- 抽查（期望 core）---')
EXP = {'极孙尚香': 3, '徐荣': 3, '谋黄月英': 3, 'SP黄月英': 3, '极陆逊': 3, '极荀彧': 2, '李傕': 1,
       '神周瑜': 2, '界吕布': 1, '公孙渊': 1, '界李儒': 2, '谋孙权': 2}
ok = 0
for n in CHECK:
    if n not in rows: print('  %-8s 缺失' % n); continue
    r = rows[n]
    hit = '✓' if r['core'] == EXP[n] else '✗ (期望%d)' % EXP[n]
    ok += (r['core'] == EXP[n])
    print('  %-8s 血%d/%d core%d %s  out%.1f ctrl%.1f sup%.1f  pos%s' % (
        n, r['hp'], r['cap'], r['core'], hit, r['out'], r['ctrl'], r['sup'], r['pos']))
print('\n抽查命中: %d/%d' % (ok, len([x for x in CHECK if x in rows])))
