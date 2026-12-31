# -*- coding: utf-8 -*-
"""
联动标签（可维护层）
====================
把"两个武将能不能配合"从 353×352 的穷举，压成 20 个标签之间的匹配。

为什么不靠状态机
----------------
衔接层（技能衔接_IR.json）里 requires 只有 51 条、带 /OTHER 的标记只有 10 个，
用它做跨武将匹配会全部落空。跨将配合真正发生在"能力供给/需求"这一层，不在
单个标记上。

标签怎么来
----------
全部从 技能IR_结构化.json 的 effects[].type / timing / raw 推导，不手写武将。
新武将进池后重跑本脚本即自动打标，不需要逐个讨论。

匹配怎么算
----------
PAIR_RULES 是"供给 → 需求"的有向表，20 行左右，人工可读可改。
一条规则命中给 w 分，每条都带证据文本，选将时能显示"为什么这两个能配"。

输出：规则资产/联动标签.json
"""
import csv
import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = Path(r'D:\sgs')
IR_FILE = ROOT / '规则资产' / '技能IR_结构化.json'
OUT = ROOT / '规则资产' / '联动标签.json'

# ---------------------------------------------------------------- 匹配矩阵
# (供给标签, 需求标签, 权重, 说明)
#
# 只收"真能作用到队友/战局"的组合。加伤、无视距离、多刀都是自己的增益，
# 传不给队友，放进跨将表就是假联动——这类重复能力属于同人自联动，
# 已由衔接层（技能衔接_IR.json）单独计价，这里不再重复。
PAIR_RULES = [
    ('GIVE_CARD',     'NEED_CARD',   1.20, '送牌/助摸，补上对方的消耗'),
    ('GIVE_CARD',     'NEED_EQUIP',  0.70, '送牌腾出装备位'),
    ('DISCARD_ENEMY', 'NEED_EMPTY',  1.10, '拆空对手手牌，配合打空手'),
    ('JUDGE_CTRL',    'JUDGE',       1.40, '改判/控顶，接住对方的判定收益'),
    ('CHAIN',         'CHAIN',       1.20, '横置叠加，属性伤害连锁'),
    ('HEAL',          'SELF_HURT',   1.00, '卖血将配治疗，敢卖敢回'),
    ('PROTECT',       'FRAGILE',     0.90, '护住三血无防的核心'),
    ('SKIP_ENEMY',    'FRAGILE',     0.60, '控住对手，等于替脆皮挡一轮'),
    ('FLIP',          'NEED_EMPTY',  0.50, '翻面压制，配合打无手牌目标'),
]


def load_ir():
    d = json.load(open(IR_FILE, encoding='utf-8'))
    items = d.get('skills') if isinstance(d, dict) else d
    if isinstance(items, dict):
        items = list(items.values())
    # 体力上限以计分结果为准（那里已经合过血量修正）
    hp = {}
    for r in csv.DictReader(open(ROOT / '输出报告' / 'IR计分_武将.csv', encoding='utf-8-sig')):
        hp[r['武将']] = float(r['体力上限'] or 4)
    G = {}
    for s in items:
        g = s.get('general')
        if not g:
            continue
        G.setdefault(g, dict(hp=hp.get(g, 4), skills=[]))['skills'].append(s)
    return G


def tag_one(gen):
    """从 IR 推标签。返回 (tags, why)，why 记录每个标签的证据。"""
    ty = {}
    evs = set()
    raw = []
    for sk in gen['skills']:
        evs.add((sk.get('timing') or {}).get('event'))
        raw.append(sk.get('raw') or '')
        for e in sk.get('effects') or []:
            t = e.get('type')
            ty[t] = ty.get(t, 0) + 1
        for o in sk.get('options') or []:
            for e in o.get('effects') or []:
                t = e.get('type')
                ty[t] = ty.get(t, 0) + 1
    text = '｜'.join(raw)
    T, why = set(), {}

    def add(tag, ev):
        if tag not in T:
            T.add(tag)
            why[tag] = ev[:40]

    if ty.get('GIVE'):
        add('GIVE_CARD', '技能含"交给/令其获得"')
    if ty.get('DRAW') and any('令其' in (s.get('raw') or '') for s in gen['skills']):
        add('GIVE_CARD', '技能令队友摸牌')
    # 下面几个标签必须"作用到别人"才算供给。给不了队友的能力放进跨将表
    # 就是假联动，宁可漏掉。
    TO_OTHER = re.compile(r'令其|一名其他角色|其他角色|对手|敌方|目标角色')

    if ty.get('HEAL') and (re.search(r'令[^。；]{0,10}回复|回复其|为其回复|视为使用【桃】|当【桃】', text)
                           or re.search(r'【桃】', text)):
        add('HEAL', '能给别人回血')
    if (ty.get('DAMAGE_PREVENT') or ty.get('IMMUNE')) and TO_OTHER.search(text):
        add('PROTECT', '替别人挡伤害')
    if ty.get('CONTROL_FLIP') and TO_OTHER.search(text):
        add('FLIP', '翻面控制对手')
    if ty.get('DISCARD') and re.search(r'弃置[^。；]{0,8}?(?:其|其他角色|对手|一名角色)', text):
        add('DISCARD_ENEMY', '弃置他人牌')
    if ty.get('CONTROL_SKIP') and TO_OTHER.search(text):
        add('SKIP_ENEMY', '令其跳过阶段')
    if ty.get('DAMAGE_BOOST'):
        add('ADD_DAMAGE', '伤害+1')
    if ty.get('DISTANCE'):
        add('NO_DIST', '无视距离/攻击范围')
    if ty.get('PEEK') or ty.get('RECORD'):
        add('JUDGE_CTRL', '控顶/判定干预')
    if ty.get('MULTI_STRIKE') or ty.get('STRIKE_REPEAT') or ty.get('STRIKE_LIMIT'):
        add('MULTI_STRIKE', '多刀/解除出杀次数')
    if ty.get('EXTRA_TARGET'):
        add('AOE', '额外目标/群伤')

    if '横置' in text:
        add('CHAIN', '涉及横置')
    if '判定' in text:
        add('JUDGE', '有判定环节')
    if re.search(r'没有手牌|空手|手牌数为零|手牌数为0', text):
        add('NEED_EMPTY', '对空手目标有收益')
    if re.search(r'装备', text):
        add('EQUIP_REL', '与装备相关')
    if 'EVENT.DAMAGE_TAKEN' in evs:
        add('SELF_HURT', '受伤后触发')

    # 需求侧：消耗大且没有自身补牌
    if ty.get('DISCARD') and not ty.get('DRAW'):
        add('NEED_CARD', '消耗大且无摸牌')
    if ty.get('STRIKE_REPEAT') and not ty.get('DRAW'):
        add('NEED_CARD', '多刀耗杀且无摸牌')
    if re.search(r'装备', text) and not ty.get('EQUIP_USE'):
        add('NEED_EQUIP', '依赖装备但自己不上装备')

    hp = gen.get('hp') or 4
    if hp <= 3 and 'PROTECT' not in T and 'HEAL' not in T:
        add('FRAGILE', '三血无防')
    return sorted(T), why


def main():
    G = load_ir()
    out = {}
    from collections import Counter
    cnt = Counter()
    for name, gen in G.items():
        tags, why = tag_one(gen)
        out[name] = dict(tags=tags, why=why)
        for t in tags:
            cnt[t] += 1
    json.dump(dict(rules=PAIR_RULES, generals=out), open(OUT, 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('武将 %d  输出 %s' % (len(out), OUT))
    print()
    print('标签分布：')
    for t, c in cnt.most_common():
        print('  %-14s %3d' % (t, c))


if __name__ == '__main__':
    main()
