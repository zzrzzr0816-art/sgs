# -*- coding: utf-8 -*-
"""技能级联动：把每个技能解析成「能给别人什么 / 自己需要什么」，再按类型配对。

和 选将引擎 的资源通道不同，这一层是**技能对技能**，并且区分「谁受益」：
    heal（可给队友回血） × hp_cost（自己卖血）   → 【青囊】喂【苦肉】
    judge_fix（改判他人判定） × judge（自己判定）→ 【鬼道】喂【洛神】
    give（交给队友牌） × need_card（自己缺牌）   → 【仁德】喂【咆哮】

**关键约束：资源必须跨角色流通才算联动。**
「视为使用一张杀」「自己摸两张」这类自我收益不算联动（队友用不上），
只作为冗余的负向项。这条约束把大量假阳性挡掉了。

CLI:
    python -X utf8 脚本/技能联动.py --pair 界张角 界甄姬
    python -X utf8 脚本/技能联动.py --skill 界张角
    python -X utf8 脚本/技能联动.py --audit
"""
import json, os, re, sys, math

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IR_PATH = os.path.join(ROOT, '输出报告', '技能IR_353.json')
GENERALS_JSON = os.path.join(ROOT, '规则资产', '小程序武将池.json')

CARD_ALIAS = {
    '杀': '杀', '闪': '闪', '桃': '桃', '酒': '酒',
    '无懈可击': '无懈', '决斗': '决斗', '南蛮入侵': '南蛮', '万箭齐发': '万箭',
    '顺手牵羊': '顺', '过河拆桥': '拆', '无中生有': '无中', '桃园结义': '桃园',
    '五谷丰登': '五谷', '乐不思蜀': '乐', '兵粮寸断': '兵粮', '闪电': '闪电',
    '借刀杀人': '借刀', '铁索连环': '铁索', '火攻': '火攻',
}
DAMAGE_CARDS = ['决斗', '南蛮', '万箭', '火攻', '杀']

FREQ_W = {
    'active': 1.0, 'once_phase': 1.0, 'per_damage': 0.9, 'passive': 0.9,
    'once_turn': 0.75, 'once_round': 0.7, 'limited': 0.45,
    'awakening': 0.4, 'mission': 0.4,
}

# (供给键, 需求键, 权重, 说明)。'%s' = 牌种/标记名必须相同；'*' = 任意该命名空间
RULES = [
    ('heal', 'hp_cost', 0.95, '回血补卖血'),
    ('heal', 'hp_cost_forced', 0.00, '（不给对方回血）'),
    ('save', 'hp_cost', 0.50, '濒死兜底'),
    ('give', 'need_card:*', 0.50, '给牌补缺口'),
    ('give', 'card:*', 0.30, '给牌补缺口'),
    ('draw_ally', 'need_card:*', 0.35, '补牌补缺口'),
    ('judge_fix', 'judge', 0.90, '改判喂判定'),
    ('judge_fix', 'judge_fix', -0.35, '改判重叠'),
    ('mark:%s', 'mark:%s', 0.80, '标记产出喂消耗'),
    ('phase_ally', 'need_card:杀', 0.60, '额外出牌喂多刀'),
    ('phase_ally', 'damage', 0.50, '额外出牌喂输出'),
    ('protect', 'hp_cost', 0.65, '保人护住卖血将'),
    ('protect', 'damage', 0.40, '保核'),
    ('control', 'damage', 0.50, '控住再打'),
    ('control', 'need_card:杀', 0.30, '控制创造输出窗口'),
    ('force_hit', 'damage', 0.40, '强命保障输出'),
    ('dist', 'damage', 0.30, '距离保障'),
    ('dist', 'need_card:杀', 0.30, '距离保障'),
    ('recycle', 'need_card:*', 0.35, '回收牌再喂'),
    ('multi', 'damage', 0.30, '多目标放大'),
    ('steal', 'need_card:*', 0.20, '拿牌补缺口'),
    # 负向：同一类资源扎堆
    ('draw', 'draw', -0.20, '过牌冗余'),
    ('damage', 'damage', -0.10, '输出冗余'),
]

# 描述词条：正则 → (侧, 键, 强度)。键名带作用域，'auto' 表示按上下文判自用/给队友
PATTERNS = [
    (r'当【([^】]+)】使用|视为使用(?:一张)?【([^】]+)】|当做【([^】]+)】', 'sup', 'card', 0.90),
    (r'当你使用或打出(?:一张)?【([^】]+)】|你使用或打出(?:一张)?【([^】]+)】', 'dem', 'card', 0.90),
    (r'弃置(?:一张|1张|两张|X张)?【([^】]+)】', 'dem', 'card', 0.80),
    (r'弃置(?:一张|1张|两张|X张)?(?:手)?牌', 'dem', 'need_card', 0.45),
    (r'失去(?:1点|一点|X点)?体力|弃置(?:1点|一点)体力', 'dem', 'hp_cost', 0.90),
    (r'回复(?:1点|一点|X点)?体力|恢复(?:1点|一点)体力', 'sup', 'heal', 0.90),
    (r'回复至|将体力回复', 'sup', 'heal', 0.60),
    (r'(?:替换|代替|更改|改判|打出一张[^。]*替换)(?:之|判定牌)|判定牌生效前', 'sup', 'judge_fix', 0.95),
    (r'观看牌堆顶|置于牌堆顶|牌堆顶的牌', 'sup', 'judge_fix', 0.55),
    (r'判定', 'dem', 'judge', 0.75),
    (r'额外的出牌阶段|进行一个额外的回合|额外出牌阶段|额外的一个出牌阶段', 'sup', 'phase', 1.00),
    (r'跳过(?:其|你的)?(?:出牌|摸牌|弃牌)阶段', 'sup', 'control', 0.60),
    (r'造成(?:1点|2点|X点|一点|两点)?(?:雷电|火焰)?伤害', 'sup', 'damage', 0.85),
    (r'伤害\+1|伤害值\+1|伤害加一', 'sup', 'damage', 0.70),
    (r'不能使用【闪】|不可闪避|无法使用【闪】|不能响应', 'sup', 'force_hit', 0.80),
    # 无双型：对方要两张闪/两张杀才抵得掉，效果等同强命
    (r'(?:需|需要|须)(?:要)?(?:打出)?(?:两|2)张【闪】(?:才能|才可|方可)抵消', 'sup', 'force_hit', 0.80),
    (r'额外指定|至多(?:两|三|四|X)名|任意名角色|额外选择(?:1|2|一|二)?个目标', 'sup', 'multi', 0.60),
    (r'令[^。]{0,10}(?:角色|其)获得(?:一张)?牌', 'sup', 'give', 0.60),
    (r'扣置|置于(?:该角色的)?武将牌旁', 'sup', 'control', 0.55),
    (r'翻面|横置|不能使用(?:手)?牌|不能(?:打出|使用)牌|弃置其(?:一张|所有)牌', 'sup', 'control', 0.70),
    # 保护必须指向“别人”：自保（防止本次伤害、自己视为出闪）不算联动，否则会出现
    # 「冯河自保」被算成“保住卖血队友”这类假阳性
    (r'代替(?:其|该角色|队友)(?:受到|承受)|令[^。]{0,12}防止[^。]{0,6}伤害|'
     r'其他角色[^。]{0,8}防止[^。]{0,6}伤害|为其[^。]{0,6}防止|'
     r'该角色受到[^。]{0,12}伤害[^。]{0,20}防止', 'sup', 'protect', 0.75),
    (r'濒死', 'sup', 'save', 0.60),
    (r'距离(?:-1|\+1|减1|加1)|攻击范围', 'sup', 'dist', 0.60),
    (r'摸(?:一|1|两|2|三|3|X)?张牌|摸至|多摸[^。；]{0,4}张|摸等量', 'sup', 'draw', 0.70),
    (r'交给', 'sup', 'give', 0.75),
    (r'获得(?:其|对方|该角色)[^。；]{0,4}?(?:手)?牌|获得(?:一名)?其他角色[^。；]{0,6}手牌|'
     r'观看(?:其|对方)?手牌|展示(?:其|对方)?(?:一张)?手牌', 'sup', 'steal', 0.50),
    (r'获得其中', 'sup', 'recycle', 0.55),
    (r'获得之|获得此牌|收回此牌', 'sup', 'recycle', 0.70),
    (r'使用任意数量的【杀】|使用任意数量|使用【杀】无次数限制|无次数限制', 'dem', 'need_card', 0.95),
    (r'将(?:两|三|四|X|任意)?张[^。]{0,8}手牌当', 'dem', 'need_card', 0.60),
    (r'拼点', 'dem', 'need_card', 0.50),
]

MARK_RE = re.compile(r'[「『“]([^」』”]{1,4})[」』”]')
ALLY_CUE = re.compile(r'交给|令(?:其|一名|任意|所有|至多)?(?:其他)?角色|令其|你和|与其他角色|该角色')
ENEMY_CUE = re.compile(r'令(?:所有)?其他角色|一名其他角色|其他角色.{0,6}(?:失去|弃置|造成)')
SELF_CUE = re.compile(r'你(?:回复|摸|使用|打出|弃置|失去)')

# 每个键在描述里必须能找到的线索，找不到就丢弃（一致性校验）
CUE = {
    'give': r'交给|给',
    'heal': r'回复|恢复',
    'heal_self': r'回复|恢复',
    'draw': r'摸',
    'draw_ally': r'摸',
    'judge_fix': r'判定|牌堆顶',
    'judge': r'判定',
    'hp_cost': r'体力',
    'hp_cost_forced': r'体力',
    'phase_ally': r'阶段|回合',
    'phase_self': r'阶段|回合',
    'damage': r'伤害',
    'force_hit': r'闪|响应',
    'control': r'翻面|横置|不能|弃置|跳过|扣置|置于',
    'protect': r'防止|免受|代替|免伤|保护',
    'dist': r'距离|范围',
    'steal': r'获得|观看|展示',
    'recycle': r'获得|收回',
    'save': r'濒死',
    'multi': r'名|额外指定',
}


def _cards_in(text):
    return [CARD_ALIAS.get(c, c) for c in re.findall(r'【([^】]+)】', text)]


def _clause(desc, pos):
    """取匹配所在的分句（以 。； 为边界），用于判断受益对象"""
    start = max(desc.rfind('。', 0, pos), desc.rfind('；', 0, pos)) + 1
    ends = [x for x in (desc.find('。', pos), desc.find('；', pos)) if x != -1]
    end = min(ends) if ends else len(desc)
    return desc[start:end]


def extract(skill):
    desc = skill.get('description') or ''
    sup, dem = {}, {}

    def add(bag, key, w):
        if w > bag.get(key, 0):
            bag[key] = round(w, 3)

    # 1) 显式牌名
    for m in re.finditer(r'【([^】]+)】', desc):
        c = CARD_ALIAS.get(m.group(1))
        if not c:
            continue
        pre = desc[max(0, m.start() - 16): m.start()]
        post = desc[m.end(): m.end() + 4]
        if re.search(r'成为|被指定|指定.{0,4}目标', pre):
            add(dem, 'target_of:' + c, 0.60)          # 成为目标：暴露面，不算可供给
        elif re.search(r'弃置|失去|交给|弃', pre):
            add(dem, 'card:' + c, 0.85)
        elif re.search(r'当你|每当|若你|一名角色', desc[:m.start()]) and re.match(r'^(?:时|后|的)', post):
            add(dem, 'card:' + c, 0.90)               # 触发条件
        elif re.search(r'视为|当做|当作|作为', pre):
            add(sup, 'card:' + c, 0.90)               # 自己视为使用：自用，不跨角色
        elif re.search(r'将[^。]{0,10}当', pre):
            add(sup, 'convert:' + c, 0.60)            # 转化：吃牌换牌，自用
            add(dem, 'need_card:*', 0.50)

    # 2) 通用词条
    for pat, side, key, w in PATTERNS:
        for m in re.finditer(pat, desc):
            bag = sup if side == 'sup' else dem
            win = _clause(desc, m.start())
            if key == 'card':
                g = [x for x in m.groups() if x]
                if not g:
                    continue
                c = CARD_ALIAS.get(g[0])
                if not c:
                    continue
                if side == 'sup' and '将' in desc[max(0, m.start() - 10):m.start()]:
                    continue                          # 「将两张手牌当」已在上面处理
                add(bag, 'card:' + c, w)
            elif key == 'need_card':
                hit = [c for c in DAMAGE_CARDS if c in _cards_in(desc)]
                if hit:
                    for c in hit:
                        add(bag, 'need_card:' + c, w)
                else:
                    add(bag, 'need_card:*', w * 0.8)
            elif key == 'heal':
                # 只有「令/使其回复」才算能补队友；「你回复」是自愈
                if re.search(r'令[^。]{0,8}(?:角色|其)[^。]{0,4}回复|其回复|该角色回复|各回复', win):
                    add(sup, 'heal', w)
                else:
                    add(sup, 'heal_self', w)
            elif key == 'draw':
                if re.search(r'令[^。]{0,8}(?:摸|各摸)|其摸|该角色摸|各摸', win):
                    add(sup, 'draw_ally', w)
                else:
                    add(sup, 'draw', w)
            elif key == 'phase':
                if re.search(r'令|交给|其他角色|队友', win):
                    add(sup, 'phase_ally', w)
                else:
                    add(sup, 'phase_self', w)
            elif key == 'hp_cost':
                if re.search(r'令', win) and not re.search(r'你(?:失去|弃置)', win):
                    add(dem, 'hp_cost_forced', w)
                else:
                    add(dem, 'hp_cost', w)
            elif key == 'give':
                # 「防止本次伤害，然后减少1点体力上限并将1张手牌交给…」是自保费用，
                # 不是主动供养队友（冯河型），不能当给牌联动
                if re.search(r'防止[^。]{0,14}伤害', win) or re.search(r'减少1点体力值?上限', win):
                    continue
                add(sup, 'give', w)
            else:
                add(bag, key, w)

    # 给牌张数：一次给出多张（遗计“其中任意张”、仁德“任意张”）按张数放大，一张 = 1.0
    if 'give' in sup:
        if re.search(r'其中任意张|任意张(?:手)?牌|交给[^。；]{0,6}任意张', desc):
            sup['give'] = round(min(2.0, sup['give'] * 2.0), 3)
        elif re.search(r'交给[^。；]{0,8}[两二三四]张', desc):
            sup['give'] = round(min(2.0, sup['give'] * 1.8), 3)

    # 3) 标记
    for m in MARK_RE.finditer(desc):
        # 「若你拥有技能“英霸”」里的引号是技能名，不是标记
        if re.search(r'技能\s*$', desc[max(0, m.start() - 4):m.start()]):
            continue
        name = m.group(1).replace('标记', '').strip()
        if 1 <= len(name) <= 4:
            add(sup, 'mark:' + name, 0.70)

    # 4) IR 兜底
    for c in skill.get('cost') or []:
        t = c.get('type')
        if t in ('discard', 'card', 'move_card'):
            add(dem, 'need_card:*', 0.40)
        elif t in ('hp', 'hp_loss'):
            add(dem, 'hp_cost', 0.80)
    for e in skill.get('effects') or []:
        t = e.get('type')
        if t == 'heal':
            add(sup, 'heal_self', 0.70)               # IR 不知道给谁，保守当自愈
        elif t == 'judge':
            add(dem, 'judge', 0.70)
        elif t == 'top_control':
            add(sup, 'judge_fix', 0.80)
        elif t == 'damage':
            add(sup, 'damage', 0.80)
        elif t == 'phase':
            add(sup, 'phase', 0.85)
        elif t == 'protect':
            # IR 只写“防止伤害”时不知道给谁：文本里没有指向别人（代替/令其/为其）就当自保
            if re.search(r'代替|令[^。]{0,12}防止|其他角色[^。]{0,8}防止|为其', desc):
                add(sup, 'protect', 0.75)
        elif t == 'control':
            # 「不能响应你对其使用的牌」是强命（对方无法出闪），不是控制
            if re.search(r'不能响应|不可响应|无法响应', desc):
                add(sup, 'force_hit', 0.80)
            else:
                add(sup, 'control', 0.65)
        elif t in ('steal', 'gain_card'):
            # 「获得牌」必须指向别人；否则是自己摸牌（覆海「获得两张牌」是自摸）
            if re.search(r'获得(?:其|一名其他角色|目标角色|伤害来源)|观看[^。]{0,6}手牌|展示[^。]{0,6}手牌', desc):
                add(sup, 'steal', 0.55)
        elif t in ('multi_target', 'multi'):
            add(sup, 'multi', 0.55)
        elif t == 'hp_loss':
            add(dem, 'hp_cost', 0.60)
        elif t == 'conversion':
            add(dem, 'need_card:*', 0.35)             # 转化要吃掉牌
        elif t == 'distance':
            add(sup, 'dist', 0.50)

    # 5) 一致性过滤：描述里找不到对应线索的键直接丢弃（防止继承/误配）
    #    描述缺失（<8 字）时无文本可查，直接信任 IR，不做过滤
    thin = len(desc.strip()) < 8
    if not thin:
        for bag in (sup, dem):
            for k in list(bag):
                ns, _, val = k.partition(':')
                cue = CUE.get(ns)
                if cue is None:
                    continue
                if ns in ('card', 'convert', 'mark'):
                    ok = val in desc
                elif ns == 'need_card':
                    ok = (val in desc) if val != '*' else bool(re.search(r'弃|手牌|杀', desc))
                else:
                    ok = bool(re.search(cue, desc))
                if not ok:
                    bag.pop(k)

    # 6) 收尾：改判源不再把自己算成判定需求方
    if 'judge_fix' in sup:
        dem.pop('judge', None)

    freq = FREQ_W.get(skill.get('frequency'), 0.7)
    return {'name': skill.get('name', '?'), 'sup': sup, 'dem': dem,
            'freq': freq, 'desc': desc}


def rule_weight(sk, dk):
    sk_ns, _, sk_val = sk.partition(':')
    dk_ns, _, dk_val = dk.partition(':')
    for rsup, rdem, rw, rlabel in RULES:
        if rw == 0:
            continue
        rs_ns, _, rs_val = rsup.partition(':')
        rd_ns, _, rd_val = rdem.partition(':')
        if sk_ns != rs_ns:
            continue
        if rs_val not in ('', '%s') and sk_val != rs_val:
            continue
        if rd_val == '*':
            if dk_ns == rd_ns:
                return rw, rlabel
            continue
        if rd_val == '%s':
            if dk_ns == rd_ns and dk_val == sk_val:
                return rw, rlabel
            continue
        if rd_val:
            if dk_ns == rd_ns and dk_val == rd_val:
                return rw, rlabel
            continue
        if dk == rdem:
            return rw, rlabel
    return None, None


def skill_pair(sa, sb):
    total, links = 0.0, []
    for (x, y) in ((sa, sb), (sb, sa)):
        for sk, sv in x['sup'].items():
            for dk, dv in y['dem'].items():
                w, label = rule_weight(sk, dk)
                if w is None:
                    continue
                if sk == dk:
                    spec = 1.0
                elif sk.startswith('card:') and dk.startswith('need_card:'):
                    spec = 0.75
                elif sk.startswith('give') and dk.startswith('card:'):
                    spec = 0.6
                else:
                    spec = 1.0
                strength = min(sv, dv) * spec * w * (0.65 + 0.35 * x['freq'])
                if abs(strength) < 0.05:
                    continue
                total += strength
                links.append((round(strength, 3), label, x['name'], y['name']))
    return total, links


PAIR_CAP = 2.0


def pair_synergy(ga, gb):
    """两武将的联动总分（逐技能对递减 + 总体封顶）"""
    best = {}
    for sa in ga['skills']:
        for sb in gb['skills']:
            t, ls = skill_pair(sa, sb)
            if abs(t) < 1e-9:
                continue
            cap = 1.0 if t > 0 else 0.5
            t2 = cap * math.tanh(t / cap)
            k = t2 / t
            for w, label, n1, n2 in ls:
                key = (label, n1, n2)
                wv = w * k
                if key not in best or abs(wv) > abs(best[key][0]):
                    best[key] = (round(wv, 3), label, n1, n2)
    links = sorted(best.values(), key=lambda z: -abs(z[0]))
    # 同一个供给技能喂同一个队友的多个技能（苦肉 / 诈降 是同一套卖血机制）只算一次
    dedup = {}
    for w, label, n1, n2 in links:
        key = (label, n1)
        if key not in dedup or abs(w) > abs(dedup[key][0]):
            dedup[key] = (w, label, n1, n2)
    links = sorted(dedup.values(), key=lambda z: -abs(z[0]))
    raw = sum(l[0] for l in links)
    total = PAIR_CAP * math.tanh(raw / PAIR_CAP)
    return total, links


def load(path=IR_PATH):
    data = json.load(open(path, encoding='utf-8'))
    # 同名技能模板：界/极/谋/志 常无描述，用同名技能最长描述补齐（机制级继承）
    tpl = {}
    for g in data:
        for s in g.get('skills', []):
            d, n = s.get('description') or '', s.get('name') or ''
            if d and len(d) > len(tpl.get(n, '')):
                tpl[n] = d
    pool = {}
    # 原文补全表：按 (武将名, 技能名) 精确取官方武将池描述，优先级高于同名继承
    gen_tpl = {}
    try:
        pd = json.load(open(GENERALS_JSON, encoding='utf-8'))
        for gg in pd.get('generals') or []:
            for ss in gg.get('skills') or []:
                d0 = (ss.get('description') or '').strip()
                if d0:
                    gen_tpl[(gg.get('name') or '', ss.get('name') or '')] = d0
    except Exception:
        gen_tpl = {}
    for g in data:
        skills = []
        for s in g.get('skills', []):
            s2 = dict(s)
            if not (s2.get('description') or '').strip():
                gd = gen_tpl.get((g.get('name') or '', s2.get('name') or ''))
                if gd:
                    s2['description'] = gd
                elif s2.get('name') in tpl:
                    s2['description'] = tpl[s2['name']]
            skills.append(extract(s2))
        pool[g['name']] = {'name': g['name'], 'hp': g['hp'], 'skills': skills}
    return pool


def _fmt_pair(a, b, pool):
    total, links = pair_synergy(pool[a], pool[b])
    print('%s + %s  技能联动 %+.2f' % (a, b, total))
    for w, label, n1, n2 in links[:10]:
        print('  %+0.2f  【%s】×【%s】  %s' % (w, n1, n2, label))
    if not links:
        print('  （无可识别的跨角色联动）')
    return total


def _audit(pool):
    empty = [n for n, g in pool.items() if not any(s['sup'] or s['dem'] for s in g['skills'])]
    print('武将 %d，解析为空 %d' % (len(pool), len(empty)))
    if empty:
        print('空：' + '、'.join(empty))
    keys = {}
    for g in pool.values():
        for s in g['skills']:
            for k in list(s['sup']) + list(s['dem']):
                keys[k] = keys.get(k, 0) + 1
    for k, v in sorted(keys.items(), key=lambda z: -z[1])[:25]:
        print('  %-18s %d' % (k, v))


def main():
    args = sys.argv[1:]
    pool = load()
    if '--audit' in args:
        _audit(pool)
        return
    if '--skill' in args:
        n = args[args.index('--skill') + 1]
        print(n, 'hp', pool[n]['hp'])
        for s in pool[n]['skills']:
            print('【%s】' % s['name'])
            print('  SUP', s['sup'])
            print('  DEM', s['dem'])
        return
    if '--pair' in args:
        i = args.index('--pair')
        _fmt_pair(args[i + 1], args[i + 2], pool)
        return
    print(__doc__)


if __name__ == '__main__':
    main()