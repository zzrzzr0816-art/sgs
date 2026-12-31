# -*- coding: utf-8 -*-
"""
从 FreeKill lua 源码提取技能机制
================================
中文描述只能猜机制，lua 是权威实现：
  player:drawCards(1)              摸 1 张
  room:loseHp(target, 1, ...)      目标失去 1 点体力（不是受到伤害）
  room:damage{...}                 造成伤害
  times = 1 + getMark(...)         每回合可发动次数
所以强度应该从这里读，而不是从"受到1点伤害"这种句子去猜主语。

本脚本先做机制清单，不做总分——先把"这个武将每回合能干什么"摆出来，
人一眼就能判断对不对，再谈加权。

用法：
  python -X utf8 脚本\lua机制提取.py mini_re
  python -X utf8 脚本\lua机制提取.py --all
"""
import csv
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
ROOT = Path(r'D:\sgs')
FK = ROOT / '研究资料'

DECL = re.compile(r'General:new\s*\(\s*\w+\s*,\s*"([a-z0-9_]+)"\s*,\s*"[a-z]+"\s*,\s*(\d+)\s*\)'
                  r'\s*(?::addSkills\s*\{([^}]*)\})?')
TRANS = re.compile(r'\["([a-z0-9_]+)"\]\s*=\s*"([^"]+)"')

# 机制识别：都是 lua 里的确定性调用
PAT = {
    'draw':    re.compile(r'(?:\w+:)?drawCards\s*\(\s*(\d+|[A-Za-z_][\w\.]*)'),
    'losehp':  re.compile(r'(?:\w+:)?loseHp\s*\(\s*([\w\.]+)\s*,\s*([^,)]+)'),
    'damage':  re.compile(r'(?:\w+:)?damage\s*\('),
    'recover': re.compile(r'(?:\w+:)?recover\s*\('),
    'discard': re.compile(r'(?:\w+:)?throwCard\w*\s*\('),
    'getcard': re.compile(r'(?:\w+:)?obtainCard\w*\s*\('),
    'maxhp':   re.compile(r'maxHp'),
    'mark':    re.compile(r'(?:\w+:)?(?:addMark|setMark)\s*\('),
    'times':   re.compile(r'times\s*=\s*function'),
}


def load_generals():
    out = {}
    for f in FK.rglob('init.lua'):
        try:
            txt = f.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            continue
        trans = {}
        for m in TRANS.finditer(txt):
            k, v = m.group(1), m.group(2)
            if k[:1] in '#$~' or ':' in k:
                continue
            trans[k] = v
        for m in DECL.finditer(txt):
            lid, hp, sk = m.group(1), int(m.group(2)), m.group(3)
            cn = trans.get(lid)
            if not cn:
                continue
            out[lid] = dict(hp=hp, cn=cn, pkg=f.parent.name,
                            skills=re.findall(r'"([^"]+)"', sk or ''),
                            dir=f.parent / 'skills')
    return out


def read_skill(d, name):
    short = name.split('__')[-1]
    for cand in (d / (short + '.lua'), d / (name + '.lua')):
        if cand.exists():
            return cand.read_text(encoding='utf-8', errors='ignore')
    return ''


def extract(txt):
    """返回该技能 lua 里能确定的机制。"""
    m = {}
    for k, pat in PAT.items():
        hits = pat.findall(txt)
        if hits:
            m[k] = hits
    return m


def summarize(txt):
    """压成一句人能读的机制描述。"""
    parts = []
    for n in PAT['draw'].findall(txt):
        parts.append('摸%s' % n)
    for who, n in PAT['losehp'].findall(txt):
        tgt = '自己' if who in ('player', 'self') else '目标'
        parts.append('%s失%s血' % (tgt, n))
    if PAT['damage'].search(txt):
        parts.append('造成伤害')
    if PAT['recover'].search(txt):
        parts.append('回复')
    if PAT['discard'].search(txt):
        parts.append('弃牌')
    if PAT['getcard'].search(txt):
        parts.append('获得牌')
    if PAT['maxhp'].search(txt):
        parts.append('体力上限')
    if PAT['mark'].search(txt):
        parts.append('标记')
    if PAT['times'].search(txt):
        parts.append('多次')
    return '、'.join(dict.fromkeys(parts)) or '—'


def main():
    pkg = sys.argv[1] if len(sys.argv) > 1 else 'mini_re'
    G = load_generals()
    rows = []
    for lid, g in sorted(G.items(), key=lambda kv: kv[1]['cn']):
        if pkg != '--all' and g['pkg'] != pkg:
            continue
        mech = []
        for s in g['skills']:
            t = read_skill(g['dir'], s)
            mech.append((s, summarize(t) if t else '缺文件'))
        rows.append((g['cn'], lid, g['hp'], g['pkg'], mech))

    print('包 %s：%d 个武将' % (pkg, len(rows)))
    print('%-10s %-22s %3s  %s' % ('武将', 'lua', '血', '技能机制'))
    for cn, lid, hp, _, mech in rows:
        print('%-10s %-22s %3d  %s' % (cn, lid, hp,
              ' ｜ '.join('%s：%s' % (s.split('__')[-1], m) for s, m in mech)))

    out = ROOT / '输出报告' / ('lua机制_%s.csv' % pkg)
    with open(out, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['武将', 'lua名', '体力', '包', '技能', 'lua技能名', '机制'])
        for cn, lid, hp, p, mech in rows:
            for s, m in mech:
                w.writerow([cn, lid, hp, p, s.split('__')[-1], s, m])
    print()
    print('输出 %s' % out)


if __name__ == '__main__':
    main()
