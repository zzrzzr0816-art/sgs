# -*- coding: utf-8 -*-
"""
技能衔接编译（Skill Link IR）v2
================================
解决的问题：很多武将必须两个技能接上才能启动（刘焉【立牧】+【图射】、
神陆逊【军略】+【绽火】、谋刘赪【掠影】+【莺舞】）。单技能 IR 只描述
"这个技能自己怎么结算"，不描述"它给下一个技能喂了什么"。

v2 相对 v1 的修正：
  1. 标记（MARK）按**名字**建命名空间：STATE.MARK:平定 / STATE.MARK:椎。
     不同名字的标记互不相通，v1 把它们混成 STATE.HAS_MARK 是错的。
  2. 标记带**归属**：SELF（自己身上）/ OTHER（给对手身上）。
     神孙策【英霸】把标记给对手，【覆海】针对"有标记的角色"→ 归属 OTHER，能连。
     神陆逊【军略】给自己，【绽火】移去自己的军略 → 归属 SELF，能连。
     两者名字不同，不能互相满足。
  3. requires 区分 **ACTIVATION（发动前提/费用）** 与 **BENEFIT（收益条件）**。
     「移去两个“椎”标记」没标记就发不了 = ACTIVATION；
     「对拥有“平定”标记的角色使用牌无距离限制」= BENEFIT。
  4. 删掉 v1 里 HAND_UP → AMPLIFY 这种过于宽泛的边。

产出：
  规则资产\技能衔接_IR.json
  输出报告\技能衔接报告.md

用法：python -X utf8 脚本\技能衔接编译.py
"""
import json
import re
import io
import sys
from collections import defaultdict, Counter

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = r'D:\sgs'
IR_IN = ROOT + r'\规则资产\技能IR_结构化.json'
POOL = ROOT + r'\规则资产\小程序武将池.json'
OUT_JSON = ROOT + r'\规则资产\技能衔接_IR.json'
OUT_MD = ROOT + r'\输出报告\技能衔接报告.md'

# ------------------------------------------------------------------ 状态谓词
STATES = {
    'STATE.NO_BASIC': '没有基本牌',
    'STATE.NO_HAND': '没有手牌',
    'STATE.HAND_GT_HP': '手牌数大于体力值',
    'STATE.HAND_LT_HP': '手牌数小于体力值',
    'STATE.JUDGE_ZONE_NONEMPTY': '判定区有牌',
    'STATE.WOUNDED': '已受伤',
    'STATE.FULL_HP': '体力值为满',
    'STATE.NO_EQUIP': '装备区没有牌',
    'STATE.CARD_USED': '本回合使用过牌',
    'STATE.DAMAGE_DEALT': '本回合造成过伤害',
    'STATE.KILL_OCCURRED': '本回合杀死过角色',
    'STATE.CHAINED': '处于连环状态',
    'STATE.FLIPPED': '处于翻面状态',
    'STATE.DECK_TOP_KNOWN': '牌堆顶已知',
    'STATE.CARD_LOST': '失去过牌',
    'STATE.NO_STRIKE_LIMIT': '出杀次数解除',
    'STATE.NO_DISTANCE': '距离限制解除',
    'STATE.EXTRA_TARGET': '可额外指定目标',
    'STATE.EXTRA_RESOLVE': '可额外结算',
    'STATE.HAND_UP': '手牌增长',
    'STATE.HAND_DOWN': '手牌减少',
    'STATE.HP_UP': '体力回复',
    'STATE.HP_DOWN': '体力/上限下降',
    'STATE.DAMAGE_PREVENTED': '伤害被防止',
    'STATE.SKILL_GAINED': '获得新技能',
    'STATE.RECORDED': '有记录',
}

# ------------------------------------------------------- 非标记类 requires
REQUIRE_RULES = [
    (r'没有基本牌|无基本牌', 'STATE.NO_BASIC'),
    (r'没有手牌|无手牌|手牌数为?0', 'STATE.NO_HAND'),
    (r'判定区有牌', 'STATE.JUDGE_ZONE_NONEMPTY'),
    (r'手牌数?大于(?:你的)?体力值', 'STATE.HAND_GT_HP'),
    (r'手牌数?小于(?:你的)?体力值', 'STATE.HAND_LT_HP'),
    (r'已受伤|体力值小于上限', 'STATE.WOUNDED'),
    (r'体力值为?满|未受伤', 'STATE.FULL_HP'),
    (r'装备区没有牌|没有装备牌|装备区无牌', 'STATE.NO_EQUIP'),
    (r'本回合(?:内)?(?:使用|打出)过', 'STATE.CARD_USED'),
    (r'本回合(?:内)?造成过伤害|累计造成', 'STATE.DAMAGE_DEALT'),
    (r'杀死过|击杀过', 'STATE.KILL_OCCURRED'),
    (r'横置|连环状态', 'STATE.CHAINED'),
    (r'翻面', 'STATE.FLIPPED'),
    (r'失去过?牌', 'STATE.CARD_LOST'),
]

PROVIDE_RULES = {
    'CONVERT': ['STATE.HAND_DOWN'],
    'DRAW': ['STATE.HAND_UP'],
    'GAIN': ['STATE.HAND_UP'],
    'DISCARD': ['STATE.HAND_DOWN'],
    'GIVE': ['STATE.HAND_DOWN'],
    'STEAL': ['STATE.HAND_UP'],
    'CONTROL_FLIP': ['STATE.FLIPPED'],
    'LINK': ['STATE.CHAINED'],
    'PEEK': ['STATE.DECK_TOP_KNOWN'],
    'JUDGE_MODIFY': ['STATE.DECK_TOP_KNOWN'],
    'DAMAGE': ['STATE.DAMAGE_DEALT'],
    'HEAL': ['STATE.HP_UP'],
    'HP_LOSE': ['STATE.HP_DOWN'],
    'HP_MAX': ['STATE.HP_DOWN'],
    'STRIKE_LIMIT': ['STATE.NO_STRIKE_LIMIT'],
    'DISTANCE': ['STATE.NO_DISTANCE'],
    'EXTRA_TARGET': ['STATE.EXTRA_TARGET'],
    'STRIKE_REPEAT': ['STATE.EXTRA_RESOLVE'],
    'DAMAGE_PREVENT': ['STATE.DAMAGE_PREVENTED'],
    'IMMUNE': ['STATE.DAMAGE_PREVENTED'],
    'SKILL_GRANT': ['STATE.SKILL_GAINED'],
    'SKILL_UPGRADE': ['STATE.SKILL_GAINED'],
    'RECORD': ['STATE.RECORDED'],
    'EQUIP_AS': ['STATE.NO_EQUIP'],
}

SELF_JUDGE_MARKS = ['乐不思蜀', '兵粮寸断', '闪电']

# 解除限制类 provides 放大的事件（v2 删除了 HAND_UP 这条过宽的映射）
AMPLIFY_MAP = {
    'STATE.NO_STRIKE_LIMIT': {'EVENT.CARD_USE', 'EVENT.CARD_TARGET_SELECT', 'EVENT.DAMAGE_DEAL'},
    'STATE.NO_DISTANCE': {'EVENT.CARD_USE', 'EVENT.CARD_TARGET_SELECT'},
    'STATE.EXTRA_TARGET': {'EVENT.CARD_TARGET_SELECT', 'EVENT.CARD_TARGETED'},
    'STATE.EXTRA_RESOLVE': {'EVENT.DAMAGE_DEAL'},
}

STRICT_STATES = {
    'STATE.JUDGE_ZONE_NONEMPTY', 'STATE.CHAINED', 'STATE.FLIPPED',
    'STATE.DECK_TOP_KNOWN', 'STATE.NO_STRIKE_LIMIT', 'STATE.NO_DISTANCE',
    'STATE.EXTRA_TARGET', 'STATE.EXTRA_RESOLVE', 'STATE.NO_EQUIP',
}


def marks_in(text):
    """抽出现过的标记名。三种写法：“X”标记 / 称为“X” / “X”数量。"""
    out = []
    for m in re.finditer(r'[“"]([^”"]{1,6})[”"]\s*(?:标记|数量|个数)', text):
        out.append(m.group(1))
    for m in re.finditer(r'称为[“"]([^”"]{1,6})[”"]', text):
        out.append(m.group(1))
    return list(dict.fromkeys(out))


def mark_owner(raw, mark):
    """标记归属：给别人的标记 vs 给自己身上的标记。"""
    for m in re.finditer(r'[“"]%s[”"]\s*标记' % re.escape(mark), raw):
        ctx = raw[max(0, m.start() - 18):m.end() + 14]
        if re.search(r'令[^。；]{0,14}获得|令其获得|交给[^。；]{0,10}获得', ctx):
            return 'OTHER'
        if re.search(r'标记的角色', ctx):
            return 'OTHER'
    return 'SELF'


def provides_of(ir):
    """从 effects 推结算后造成的状态，带证据与归属。"""
    prov = {}
    raw = ir['raw']
    effs = list(ir.get('effects') or [])
    for o in ir.get('options') or []:
        effs.extend(o.get('effects') or [])
    for e in effs:
        t = e.get('type')
        txt = e.get('text') or t
        for st in PROVIDE_RULES.get(t, []):
            prov.setdefault(st, txt)
        if t == 'MARK':
            names = marks_in(txt) or marks_in(raw)
            for nm in names:
                prov['STATE.MARK:%s/%s' % (nm, mark_owner(raw, nm))] = txt
        if t == 'CONVERT' and e.get('card') in SELF_JUDGE_MARKS and '对自己' in txt:
            prov['STATE.JUDGE_ZONE_NONEMPTY'] = txt
    return prov


def requires_of(ir):
    """启动前提（ACTIVATION）与收益条件（BENEFIT），带归属。"""
    raw = ir['raw']
    text = raw + '|' + '|'.join(ir.get('condition') or []) + '|' + '|'.join(ir.get('requirement') or [])
    out = []
    for pat, st in REQUIRE_RULES:
        if re.search(pat, text) and st not in [x[0] for x in out]:
            out.append((st, 'BENEFIT', 'SELF'))
    for nm in marks_in(raw):
        quoted = r'[“"]%s[”"]' % re.escape(nm)
        # 只有出现「移去/移除/消耗该标记」或「该标记数量」才是对标记的需求；
        # 单纯「获得/称为」是本技能自己在产出，不构成 require。
        act = re.search(quoted + r'\s*数量|(?:移去|移除|消耗)[^。；]{0,8}' + quoted, raw)
        ben = re.search(r'(?:拥有|带有|有)' + quoted + r'\s*标记', raw)
        if act:
            out.append(('STATE.MARK:%s/SELF' % nm, 'ACTIVATION', 'SELF'))
        elif ben:
            owner = 'OTHER' if re.search(quoted + r'\s*标记的角色', raw) else 'SELF'
            out.append(('STATE.MARK:%s/%s' % (nm, owner), 'BENEFIT', owner))
    return out


def build_links(skills):
    links = []
    for a in skills:
        pa = a['provides']
        ra = [(s, t, o) for s, t, o in a['requires']]
        # SELF_LOCK：同一技能自己满足自己（自己造标记自己吃收益等）
        for st in set(pa) & set(x[0] for x in ra):
            typ = next((t for s, t, o in ra if s == st), 'BENEFIT')
            links.append(dict(from_=a['skill'], to=a['skill'], state=st, kind='SELF_LOCK',
                              strength=0.85 if typ == 'BENEFIT' else 0.7,
                              evidence=pa[st],
                              why='自身产生 %s 并以此为前提，形成内部闭环' % _label(st)))
        for b in skills:
            if a is b:
                continue
            for st, typ, owner in b['requires']:
                if st not in pa:
                    continue
                if st.startswith('STATE.MARK:'):
                    base = 1.0 if typ == 'ACTIVATION' else 0.75
                else:
                    base = 1.0 if st in STRICT_STATES else 0.6
                links.append(dict(from_=a['skill'], to=b['skill'], state=st, kind='FEED',
                                  strength=base,
                                  evidence='%s ｜ %s' % (pa[st], _req_evidence(b['raw'], st)),
                                  why='%s 提供 %s，%s 据此%s' % (
                                      a['skill'], _label(st), b['skill'],
                                      '才能发动' if typ == 'ACTIVATION' else '获得收益')))
            for st, evs in AMPLIFY_MAP.items():
                if st in pa and b['event'] in evs:
                    links.append(dict(from_=a['skill'], to=b['skill'], state=st, kind='AMPLIFY',
                                      strength=0.9,
                                      evidence='%s ｜ %s 监听 %s' % (pa[st], b['skill'], b['event']),
                                      why='%s 提高 %s 的触发频次，%s 每次触发都结算' % (
                                          a['skill'], b['event'], b['skill'])))
    seen, uniq = set(), []
    for l in links:
        k = (l['from_'], l['to'], l['state'], l['kind'])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(l)
    return uniq


def _label(st):
    if st.startswith('STATE.MARK:'):
        nm, owner = st.split(':', 1)[1].split('/')
        return '“%s”标记(%s)' % (nm, '对手身上' if owner == 'OTHER' else '自己身上')
    return STATES.get(st, st)


def _req_evidence(raw, st):
    if st.startswith('STATE.MARK:'):
        nm = st.split(':', 1)[1].split('/')[0]
        m = re.search(r'[^。；]{0,10}[“"]%s[”"]\s*标记' % re.escape(nm), raw)
        return m.group(0).strip() if m else nm
    for pat, s in REQUIRE_RULES:
        if s == st:
            m = re.search(pat, raw)
            if m:
                return m.group(0)
    return st


def main():
    irs = json.load(open(IR_IN, encoding='utf-8'))
    by_general = defaultdict(list)
    for ir in irs:
        t = ir.get('timing') or {}
        by_general[ir['general']].append(dict(
            skill=ir['skill'], event=t.get('event'), owner=t.get('owner'),
            raw=ir['raw'], condition=ir.get('condition') or [],
            requirement=ir.get('requirement') or [],
            effects=ir.get('effects') or [], options=ir.get('options') or [],
            status=(ir.get('parse') or {}).get('status'),
        ))

    out, kind_stat = [], Counter()
    for general, skills in by_general.items():
        for s in skills:
            s['requires'] = requires_of(s)
            s['provides'] = provides_of(s)
        links = build_links(skills)
        for l in links:
            kind_stat[l['kind']] += 1

        own_prov = set()
        for s in skills:
            own_prov |= set(s['provides'])
        unmet = []
        for s in skills:
            for st, typ, owner in s['requires']:
                if typ == 'ACTIVATION' and st not in own_prov:
                    unmet.append('%s 缺 %s' % (s['skill'], _label(st)))
                    if st.startswith('STATE.MARK:'):
                        unmet[-1] += '（需队友先造标记）'

        out.append(dict(
            general=general,
            skills=[dict(skill=s['skill'], event=s['event'], owner=s['owner'],
                         requires=[dict(state=st, type=typ, owner=own) for st, typ, own in s['requires']],
                         provides=sorted(s['provides'].keys()),
                         status=s['status']) for s in skills],
            links=[dict(from_=l['from_'], to=l['to'], state=l['state'], kind=l['kind'],
                        strength=l['strength'], evidence=l['evidence'], why=l['why']) for l in links],
            link_total=round(sum(l['strength'] for l in links), 3),
            unmet_activation=list(dict.fromkeys(unmet)),
            needs_partner=bool(unmet),
        ))

    out.sort(key=lambda r: -r['link_total'])
    json.dump(dict(schema='skill-link-ir/2', states=STATES, count=len(out), generals=out),
              open(OUT_JSON, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    n_link = sum(1 for r in out if r['links'])
    n_unmet = sum(1 for r in out if r['needs_partner'])
    lines = ['# 技能衔接 IR 报告', '',
             '结论：%d 个武将中 %d 个存在技能衔接（SELF_LOCK %d / FEED %d / AMPLIFY %d），'
             '%d 个武将存在"自己补不上、只能靠队友"的启动前提。' % (
                 len(out), n_link, kind_stat['SELF_LOCK'], kind_stat['FEED'],
                 kind_stat['AMPLIFY'], n_unmet), '',
             '## 衔接强度前 25', '', '| 武将 | 衔接分 | 边数 | 主要衔接 |', '|---|---:|---:|---|']
    for r in out[:25]:
        brief = '；'.join('%s→%s[%s]' % (l['from_'], l['to'], l['kind'][:4]) for l in r['links'][:3])
        lines.append('| %s | %.2f | %d | %s |' % (r['general'], r['link_total'], len(r['links']), brief))
    lines += ['', '## 需要队友补前提的武将（选将时不能当独立强度）', '']
    for r in out:
        if not r['unmet_activation']:
            continue
        lines.append('- %s：%s' % (r['general'], '；'.join(r['unmet_activation'])))
    lines += ['', '## 抽样明细', '']
    for nm in ['刘焉', '神孙策', '神陆逊', '谋刘赪', '诸葛瞻']:
        r = next((x for x in out if x['general'] == nm), None)
        if not r:
            continue
        lines.append('### %s（衔接分 %.2f）' % (nm, r['link_total']))
        lines.append('')
        for s in r['skills']:
            lines.append('- 【%s】event=%s requires=%s provides=%s' % (
                s['skill'], s['event'],
                '、'.join('%s/%s' % (x['state'].replace('STATE.', ''), x['type']) for x in s['requires']) or '无',
                '、'.join(x.replace('STATE.', '') for x in s['provides']) or '无'))
        for l in r['links']:
            lines.append('- %s → %s [%s · %s] %s' % (l['from_'], l['to'], l['kind'], l['state'].replace('STATE.', ''), l['why']))
        lines.append('')
    open(OUT_MD, 'w', encoding='utf-8').write('\n'.join(lines))

    print('generals %d  links %d  self_lock %d  feed %d  amplify %d  needs_partner %d' % (
        len(out), sum(kind_stat.values()), kind_stat['SELF_LOCK'], kind_stat['FEED'],
        kind_stat['AMPLIFY'], n_unmet))
    print('输出', OUT_JSON)
    print('输出', OUT_MD)


if __name__ == '__main__':
    main()