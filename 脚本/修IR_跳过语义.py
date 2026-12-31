# -*- coding: utf-8 -*-
"""修正 IR 的 CONTROL_SKIP 误标（v2：递归处理 options 内部）。
- 自己跳过阶段（代价）→ COST_SKIP
- 令对手跳过（真控制）→ 保留 CONTROL_SKIP + owner=OPPONENT
- 引用/触发条件/帮对手 → 删除
"""
import json, os
os.chdir(r'D:\sgs')

ir = json.load(open(r'规则资产\技能IR_结构化.json', encoding='utf-8'))

SELF = {('朱桓', '奋励'), ('夏侯霸', '神速'), ('极张春华', '清绝'), ('极荀彧', '王佐'),
        ('极司马懿', '隐忍'), ('界朱桓', '奋励'), ('界刘禅', '放权'), ('界夏侯渊', '神速'),
        ('刘禅', '放权'), ('陆绩', '整论'), ('夏侯渊', '神速'), ('孔融', '礼让'), ('谋夏侯渊', '神速')}
OPP = {('极何太后', '覆胤')}
DROP = {('朱桓', '平寇'), ('界朱桓', '平寇'), ('界徐晃', '截辎'), ('山涛', '节身')}

def walk(s):
    """返回该技能所有 effects 列表的引用（顶层 + options 内）"""
    out = [s.get('effects') or []]
    for op in (s.get('options') or []):
        out.append(op.get('effects') or [])
    return out

stat = {'self': 0, 'opp': 0, 'drop': 0}
for r in ir:
    key = (r['general'], r['skill'])
    lists = walk(r)
    hit = any(isinstance(e, dict) and e.get('type') == 'CONTROL_SKIP'
              for L in lists for e in L)
    if not hit:
        continue
    if key in SELF:
        for L in lists:
            for e in L:
                if isinstance(e, dict) and e.get('type') == 'CONTROL_SKIP':
                    e['type'] = 'COST_SKIP'
                    e['_note'] = '自己跳过阶段=代价'
        stat['self'] += 1
    elif key in OPP:
        for L in lists:
            for e in L:
                if isinstance(e, dict) and e.get('type') == 'CONTROL_SKIP':
                    e['owner'] = 'OPPONENT'
                    e['_note'] = '令对手跳过=真控制'
        stat['opp'] += 1
    elif key in DROP:
        r['effects'] = [e for e in (r.get('effects') or [])
                        if not (isinstance(e, dict) and e.get('type') == 'CONTROL_SKIP')]
        for op in (r.get('options') or []):
            op['effects'] = [e for e in (op.get('effects') or [])
                             if not (isinstance(e, dict) and e.get('type') == 'CONTROL_SKIP')]
        stat['drop'] += 1
    else:
        print('!! 未分类:', key, r['raw'][:70])

json.dump(ir, open(r'规则资产\技能IR_修正.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('v2 修正完成:', stat)

# 校验：还剩多少 CONTROL_SKIP
left = []
for r in ir:
    for L in walk(r):
        for e in L:
            if isinstance(e, dict) and e.get('type') == 'CONTROL_SKIP':
                left.append((r['general'], r['skill'], e.get('owner', '-')))
print('剩余 CONTROL_SKIP:', left)
