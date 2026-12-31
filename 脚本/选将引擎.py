# -*- coding: utf-8 -*-
"""2v2 选将引擎：机制级联动 + 精确枚举 + 刷新决策（纯算法、纯标准库，不调用模型）。

回答两个问题：
  1) 给 10 个框，选哪两个武将组合分最高；为什么（命中了哪些联动通道）；
  2) 如果当前组合不够好，先刷哪个框、刷完期望多少、什么时候停。

设计原则：
  - 联动从“技能单位”和“IR 效果/费用”推导，不写武将名，新增武将自动进池；
  - 联动通道只有十几条，权重可规则给定，也可由对局数据回归得到（见 校验联动.py）；
  - 全部确定性枚举：10 框 = 45 对；刷新期望 = 全池精确期望，单次 < 1s。

用法：
  python -X utf8 脚本/选将引擎.py 界黄盖 华佗 界张角 界甄姬 神吕布 极貂蝉 志张角 谋诸葛亮 极刘备 神孙策
  python -X utf8 脚本/选将引擎.py --top 10 --refresh 3  ...
  python -X utf8 脚本/选将引擎.py --pure  ...        # 只看纯强度，做对照
  python -X utf8 脚本/选将引擎.py --explain 界黄盖 华佗
  python -X utf8 脚本/选将引擎.py --json ...          # 输出 JSON，便于实机调用
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import 技能联动 as SKILL
    _SK_POOL = SKILL.load()
except Exception as _e:      # 缺文件时退化为纯资源通道
    SKILL, _SK_POOL = None, {}
    print('[warn] 技能联动模块不可用，仅用资源通道：%s' % _e, file=sys.stderr)

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '输出报告'
ASSET = ROOT / '规则资产'
CFG = json.loads((ASSET / '2v2_评分参数.json').read_text(encoding='utf-8'))

DIMS = ['牌', '杀', '目标', '血量', '回合', '装备', '标记', '判定', '回复', '防御', '输出', '控制', '保护', '转化']
DI = {d: i for i, d in enumerate(DIMS)}
R = len(DIMS)

UNIT_SUP = dict(CFG['单位供给'])
UNIT_SUP.update({
    '闪桃转化': {'防御': 0.5, '回复': 0.3, '转化': 0.4},
    '濒死/复活': {'回复': 0.5, '保护': 0.3},
    '距离/范围': {'目标': 0.8},
    '额外出牌阶段': {'回合': 1.0},
    '装备/标记': {'装备': 0.5, '标记': 0.8},
})
UNIT_DEM = dict(CFG['单位需求'])
UNIT_DEM.update({
    '闪桃转化': {'牌': 0.6, '转化': 0.6},
    '杀伤害': {'杀': 1.0},
    '加伤': {'杀': 0.8},
    '强命': {'杀': 0.7},
    '多刀/额外目标': {'杀': 0.8},
})

# 联动通道：(名称, 侧A, 维度A, 侧B, 维度B, 规则权重, 说明)
# 取值方式 min(A,B)：供给与需求取短板，多出来的部分不额外加分。
CHANNELS = [
    ('牌→牌', 'sup', '牌', 'dem', '牌', 1.00, '过牌/给牌补给缺牌'),
    ('牌→杀', 'sup', '牌', 'dem', '杀', 1.00, '过牌换杀，养多刀/加伤'),
    ('回合→杀', 'sup', '回合', 'dem', '杀', 1.20, '额外出牌阶段换更多杀'),
    ('回复→血', 'sup', '回复', 'dem', '血量', 1.20, '回血补自损（卖血发动机）'),
    ('防御→血', 'sup', '防御', 'dem', '血量', 0.80, '免伤护住卖血/压血将'),
    ('保护→输出', 'sup', '保护', 'sup', '输出', 0.90, '保核：给牌/保护养核心输出'),
    ('控制→输出', 'sup', '控制', 'sup', '输出', 0.90, '控住再打，输出更容易兑现'),
    ('判定→判定', 'sup', '判定', 'dem', '判定', 1.20, '改判/控顶配判定技'),
    ('标记→标记', 'sup', '标记', 'dem', '标记', 0.80, '标记产出配标记消耗'),
    ('距离→输出', 'sup', '目标', 'dem', '输出', 0.50, '距离/范围保障输出落点'),
    ('牌→转化', 'sup', '牌', 'dem', '转化', 0.60, '过牌喂养转化技（印牌）'),
    ('争抢牌', 'dem', '牌', 'dem', '牌', -0.50, '双方都吃牌，牌荒'),
    ('冗余过牌', 'sup', '牌', 'sup', '牌', -0.30, '双过牌，牌溢出'),
    ('冗余输出', 'sup', '输出', 'sup', '输出', -0.20, '双输出，边际递减'),
    ('双脆', 'sup', '防御', 'sup', '防御', -0.20, '都不带防，团队脆'),
]
CH_NAMES = [c[0] for c in CHANNELS]
RULE_W = [c[5] for c in CHANNELS]
SCALE = 0.8          # 联动原始值 -> 组合分；与“胜率斜率”同量纲
SYN_CAP = 2.0        # 联动分封顶。技能级联动每条都能指到具体技能对，
                     # 但仍未被对局数据验证（见 输出报告/联动校验.md），
                     # 因此只允许改变 2 分以内的强度排序，不许翻盘。
SKILL_GAIN = 3.0     # 技能级联动原始值 -> 组合分。原始值 0.55 是“金标准级”联动
                     # （张角×甄姬、华佗×黄盖），乘 3 后约 1.7 分，才能和常见
                     # 1~2 分的强度差正面对抗；不乘增益时 0.5 分永远打不过强度排序。
POS_W = 0.45         # 位置适配权重。两人位置分合计最高 6，折 2.7 分，
                     # 刚好能压过 2 分以内的强度差，但不至于把弱将塞进一号位。

WEIGHT_FILE = ASSET / '联动权重.json'


def sat(x: float) -> float:
    """边际递减：0->0, 1->0.67, 2->1.0, 4->1.33"""
    return x / (1.0 + x / 2.0)


# ------------------------------------------------------------------ 载入
def load_strength():
    rows = list(csv.DictReader(open(REPORT / '计分项_武将汇总.csv', encoding='utf-8-sig')))
    names = [r['武将'] for r in rows]
    s = [float(r['总分']) for r in rows]
    hp = [float(r['体力上限']) for r in rows]
    pos = [[float(r.get('位%d' % k) or 0.0) for k in range(1, 5)] for r in rows]
    return names, s, hp, pos


def load_units(idx):
    units = {}
    for r in csv.DictReader(open(REPORT / '技能单位拆解.csv', encoding='utf-8-sig')):
        g, u = r['武将'], r['单位']
        if g not in idx:
            continue
        units.setdefault(g, {})
        units[g][u] = units[g].get(u, 0.0) + abs(float(r['小计']))
    return units


def write_json_atomic(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(path)


def load_ir(idx, G):
    ir = json.loads((REPORT / '技能IR_353.json').read_text(encoding='utf-8'))
    keys = ('judge', 'top_control', 'mark', 'resource', 'conversion',
            'heal_conv', 'kill_conv', 'dodge_conv')
    tags = {k: [0.0] * G for k in keys}
    pack = {}
    for g in ir:
        n = g.get('name')
        if n not in idx:
            continue
        i = idx[n]
        pack[i] = g['id'].rsplit('/', 1)[0].split('/')[0]
        eff_all = set()
        desc_all = []
        for sk in g.get('skills') or []:
            for e in sk.get('effects') or []:
                if e.get('type'):
                    eff_all.add(e['type'])
            d = sk.get('description') or ''
            if d:
                desc_all.append(d)
        text = ' '.join(desc_all)
        tags['judge'][i] = 1.0 if 'judge' in eff_all else 0.0
        tags['mark'][i] = 1.0 if 'mark' in eff_all else 0.0
        tags['resource'][i] = 1.0 if 'resource' in eff_all else 0.0
        tags['conversion'][i] = 1.0 if 'conversion' in eff_all else 0.0
        # 文本兜底（机制级，不认武将名）：改判/替换判定牌、印桃/杀/闪
        if ('替换' in text and '判定' in text) or '改判' in text or '更改判定' in text:
            tags['top_control'][i] = 1.0
        if 'top_control' in eff_all:
            tags['top_control'][i] = 1.0
        if '当【桃】' in text or '视为使用一张【桃】' in text or '视为使用【桃】' in text:
            tags['heal_conv'][i] = 1.0
        if '当【杀】' in text or '视为使用【杀】' in text:
            tags['kill_conv'][i] = 1.0
        if '当【闪】' in text or '视为使用【闪】' in text:
            tags['dodge_conv'][i] = 1.0
    return tags, pack, ir


def build():
    names, s, hp, pos = load_strength()
    idx = {n: i for i, n in enumerate(names)}
    G = len(names)
    units = load_units(idx)
    tags, pack, ir = load_ir(idx, G)

    SUP = [[0.0] * R for _ in range(G)]
    DEM = [[0.0] * R for _ in range(G)]

    for g, ud in units.items():
        i = idx[g]
        for u, x in ud.items():
            xs = sat(x)
            for d, w in UNIT_SUP.get(u, {}).items():
                SUP[i][DI[d]] += xs * w
            for d, w in UNIT_DEM.get(u, {}).items():
                DEM[i][DI[d]] += xs * w

    # IR 费用：弃牌/交牌 -> 吃牌；失去体力 -> 吃血
    for g in ir:
        n = g.get('name')
        if n not in idx:
            continue
        i = idx[n]
        for sk in g.get('skills') or []:
            for c in sk.get('cost') or []:
                t = str(c.get('type'))
                a = float(c.get('amount') or 1)
                if t in ('discard', 'card', 'move_card'):
                    DEM[i][DI['牌']] += 0.30 * a
                elif t in ('hp', 'hp_loss'):
                    DEM[i][DI['血量']] += 0.35 * a
                elif t in ('mark', 'resource'):
                    DEM[i][DI['标记']] += 0.30 * a

    for i in range(G):
        SUP[i][DI['判定']] += tags['top_control'][i] * 1.0
        DEM[i][DI['判定']] += tags['judge'][i] * 1.0
        SUP[i][DI['标记']] += tags['mark'][i] * 0.6
        DEM[i][DI['标记']] += tags['resource'][i] * 0.6
        SUP[i][DI['转化']] += tags['conversion'][i] * 0.5
        DEM[i][DI['转化']] += tags['conversion'][i] * 0.5
        SUP[i][DI['回复']] += tags['heal_conv'][i] * 0.6
        SUP[i][DI['杀']] += tags['kill_conv'][i] * 0.5
        SUP[i][DI['防御']] += tags['dodge_conv'][i] * 0.35

    # 按体量归一，避免技能多的武将天然协同高
    for i in range(G):
        ts = sum(SUP[i])
        td = sum(DEM[i])
        if ts > 0:
            SUP[i] = [x / (1.0 + ts / 3.0) for x in SUP[i]]
        if td > 0:
            DEM[i] = [x / (1.0 + td / 3.0) for x in DEM[i]]

    aoe = [sat(units.get(n, {}).get('AOE', 0.0)) for n in names]

    # ---- 定位：核心 / 辅助 / 均衡
    # 辅助度 = 能给队友的东西（给牌、回血、保护、补牌、改判、控制），按技能频次加权
    ALLY_W = {'give': 1.0, 'heal': 1.0, 'protect': 0.9, 'draw_ally': 0.8,
              'judge_fix': 0.7, 'save': 0.6, 'control': 0.5, 'steal': 0.3}
    sup_raw = []
    for n in names:
        g = _SK_POOL.get(n)
        v = 0.0
        if g:
            for sk in g['skills']:
                for k, wv in sk['sup'].items():
                    base = ALLY_W.get(k.partition(':')[0])
                    if base:
                        v += base * wv * sk['freq']
        sup_raw.append(v)
    mx = max(sup_raw) or 1.0
    support = [x / mx for x in sup_raw]

    order = sorted(range(G), key=lambda i: s[i])
    carry = [0.0] * G
    for rank, i in enumerate(order):
        carry[i] = rank / max(1, G - 1)

    # 辅助度分位：用池内排名而不是写死阈值，全池换了武将也不会失效
    sup_rank = sorted(range(G), key=lambda i: support[i])
    sup_pct = [0.0] * G
    for rank, i in enumerate(sup_rank):
        sup_pct[i] = rank / max(1, G - 1)

    role = []
    for i in range(G):
        is_sup = sup_pct[i] >= 0.75 and carry[i] < 0.85
        is_core = carry[i] >= 0.80
        if is_core and not is_sup:
            role.append('核心')
        elif is_sup and not is_core:
            role.append('辅助')
        else:
            role.append('均衡')

    return dict(names=names, idx=idx, s=s, hp=hp, pos=pos, SUP=SUP, DEM=DEM,
                tags=tags, pack=pack, aoe=aoe,
                support=support, sup_pct=sup_pct, carry=carry, role=role)


AMP_CAP = 1.2      # 辅助放大封顶：只把「单强+辅助」抬到能和双核掰手腕，不越级
AMP_K = 1.6        # 放大强度：辅助度 × 核心分位余量
AMP_MIN_SUP = 0.25 # 辅助度低于此值不算“有人收资源”


def archetype_amp(P, i, j):
    """单强+纯辅助 的乘法效应；双辅 / 双核 给负向修正。

    判据：把两人按核心分位排序，辅助方 = 核心分位较低的那个。
    只有当“低核心方”确实在给资源（辅助度够）时，才把它当成辅助，
    用它的辅助度去放大高核心方的兑现。这样“强将自己也顺手给牌”
    不会被误判成“别人在养他”。
    """
    si, sj = P['support'][i], P['support'][j]
    ci, cj = P['carry'][i], P['carry'][j]

    # 双辅：两个都在给别人资源，没人把这部分兑现成分数
    if si >= AMP_MIN_SUP and sj >= AMP_MIN_SUP and max(ci, cj) < 0.70:
        return -0.40, '双辅（没人收资源）'
    # 双核：两个都要牌要活，资源挤兑（只做小罚，不否决）
    if ci >= 0.85 and cj >= 0.85:
        return -0.15, '双核（互相争资源）'

    # 低核方当辅助，高核方当核心
    if ci <= cj:
        low, high, sup = i, j, si
    else:
        low, high, sup = j, i, sj
    if sup < AMP_MIN_SUP:
        return 0.0, ''
    v = AMP_K * sup * max(0.0, P['carry'][high] - 0.35)
    if v <= 0.02:
        return 0.0, ''
    return min(AMP_CAP, v), '单核+辅助（%s 供 %s 兑现）' % (P['names'][low], P['names'][high])


def load_weights():
    if WEIGHT_FILE.exists():
        d = json.loads(WEIGHT_FILE.read_text(encoding='utf-8'))
        w = [float(d['weights'].get(k, 0.0)) for k in CH_NAMES]
        return w, float(d.get('scale', SCALE)), d.get('source', '拟合')
    return list(RULE_W), SCALE, '规则初版'


# ------------------------------------------------------------------ 联动
def channel_values(P, i, j):
    sup, dem = P['SUP'], P['DEM']
    out = []
    for (_, sa, da, sb, db, _, _) in CHANNELS:
        a = sup[i][DI[da]] if sa == 'sup' else dem[i][DI[da]]
        b = sup[j][DI[db]] if sb == 'sup' else dem[j][DI[db]]
        c = sup[j][DI[da]] if sa == 'sup' else dem[j][DI[da]]
        d = sup[i][DI[db]] if sb == 'sup' else dem[i][DI[db]]
        out.append(min(a, b) + min(c, d))
    aoe = P['aoe']
    pen = -0.5 * (aoe[i] * (1 - sup[j][DI['防御']]) + aoe[j] * (1 - sup[i][DI['防御']]))
    return out, pen


_CACHE = {}
_PURE = [False]     # --pure 时彻底关掉联动与打法，只算纯强度


def pair_synergy(P, w, i, j, scale=SCALE, cap=SYN_CAP):
    """组合联动 = 技能级联动（主）+ 资源通道（只取其正向的 25%）+ 负向罚项"""
    if _PURE[0]:
        feats, pen = channel_values(P, i, j)
        return (0.0, feats, pen, [])
    key = (i, j) if i < j else (j, i)
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    feats, pen = channel_values(P, i, j)
    pos = sum(max(0.0, w[k] * feats[k]) for k in range(len(w)))
    neg = sum(min(0.0, w[k] * feats[k]) for k in range(len(w)))
    res_pos = cap * _tanh(pos * scale / cap)
    res_neg = cap * _tanh(neg * scale / cap)

    sk_syn, links = 0.0, []
    if SKILL and P['names'][i] in _SK_POOL and P['names'][j] in _SK_POOL:
        sk_syn, links = SKILL.pair_synergy(_SK_POOL[P['names'][i]], _SK_POOL[P['names'][j]])
        # 显示口径与计分口径必须一致：不然用户看到「+0.15」却拿到 +0.45，会以为算错了
        agg, order = {}, []
        for c, lb, a, b in links:
            key = (a, b)
            if key not in agg:
                agg[key] = [0.0, lb]
                order.append(key)
            agg[key][0] += c * SKILL_GAIN
        links = [(round(agg[k][0], 3), agg[k][1], k[0], k[1]) for k in order]
        sk_syn *= SKILL_GAIN

    # 联动只认技能级证据。资源通道（牌→牌、冗余过牌…）是抽象层，不再冒充联动：
    #   正向一律不计分，负向（两人抢同一资源的内耗）单列为 syn_neg。
    #   这样「技能层为 0」时，联动就显示 0，不会被抽象通道凑出一个数字。
    amp, amp_note = archetype_amp(P, i, j)
    # 资源通道的负项（res_neg）不再计分：它来自抽象通道，说不清是哪两张牌在抢，
    # 却系统性压低所有“双核”组合，用户看到的 -0.45 里有一半没有出处。
    # 只保留可解释的：技能级联动 + 打法归纳（双核/双辅/单核+辅助）。
    syn = sk_syn + max(-0.4, amp)
    if abs(amp) > 0.02:
        links = sorted(links + [(round(amp, 3), amp_note, '', '')],
                       key=lambda z: -abs(z[0]))
    if syn > cap:
        syn = cap
    elif syn < -cap:
        syn = -cap
    val = (syn, feats, pen, links)
    _CACHE[key] = val
    return val


def _tanh(x: float) -> float:
    if x > 20:
        return 1.0
    if x < -20:
        return -1.0
    e = 2.718281828459045
    a = e ** x
    b = e ** -x
    return (a - b) / (a + b)


# ------------------------------------------------------------------ 选将
SEAT_ASSIGN = {
    '14': ((0, 3), (3, 0)),            # 我方坐 1、4 号位
    '23': ((1, 2), (2, 1)),            # 我方坐 2、3 号位
    'any': ((0, 3), (3, 0), (1, 2), (2, 1)),
}


def seat_bonus(P, i, j, group='any'):
    """2v2 座位分工：同队占 (1,4) 或 (2,3)。
    1 号位先手压制、2 号位抗压卖血、3 号位反制、4 号位小抗压+回合外联动。
    两个人谁打哪个位，在给定座位组里取最合适的一组。"""
    best = (-1.0, 0, 3)
    for sa, sb in SEAT_ASSIGN.get(group, SEAT_ASSIGN['any']):
        v = P['pos'][i][sa] + P['pos'][j][sb]
        if v > best[0]:
            best = (v, sa, sb)
    return best


def choose(P, w, scale, boxes, top=10, cap=SYN_CAP, seat='any'):
    names, s = P['names'], P['s']
    b = len(boxes)
    pairs = []
    for x in range(b):
        for y in range(x + 1, b):
            i, j = boxes[x], boxes[y]
            syn, v, pen, links = pair_synergy(P, w, i, j, scale, cap)
            pb, sa, sb = seat_bonus(P, i, j, seat)
            pairs.append(dict(i=i, j=j, syn=syn, pen=pen, feats=v, links=links,
                              pos=pb, seat=(sa + 1, sb + 1),
                              total=s[i] + s[j] + syn + POS_W * pb))
    pairs.sort(key=lambda p: -p['total'])
    return pairs[:top], pairs


def _fmt_link(x, lb, a, b):
    """技能对显示成【技】×【技】，打法/罚项显示成标签"""
    if a and b:
        return f"【{a}】×【{b}】{x:+.2f}"
    return f"{lb}{x:+.2f}"


def why_text(p, w, k=2):
    """只认技能级证据；没有就直说无联动，不拿抽象通道凑数"""
    links = p.get('links') or []
    if links:
        return '、'.join(_fmt_link(x, lb, a, b) for x, lb, a, b in links[:k])
    if abs(p.get('syn', 0.0)) < 0.005:
        return '无技能联动'
    return '无技能联动（内耗%+.2f）' % p['syn']


def main_reason(p, w, k=3):
    links = p.get('links') or []
    if links:
        out = []
        for c, lb, a, b in links[:k]:
            if a and b:
                out.append(dict(技能A=a, 技能B=b, 规则=lb, 贡献=round(c, 3)))
            else:
                out.append(dict(规则=lb, 贡献=round(c, 3)))
        return out
    if abs(p.get('syn', 0.0)) < 0.005:
        return [dict(规则='无技能联动', 贡献=0.0)]
    return [dict(规则='无技能联动（内耗）', 贡献=round(p['syn'], 3))]


def why_list(p, w, k=2):
    links = p.get('links') or []
    if links:
        return [_fmt_link(x, lb, a, b) for x, lb, a, b in links[:k]]
    return [a for a, _b, c in top_channels(p['feats'], w, k)]


def top_channels(feats, w, k=3):
    vals = [(CH_NAMES[n], feats[n], w[n] * feats[n]) for n in range(len(CH_NAMES))]
    vals.sort(key=lambda t: -abs(t[2]))
    return [t for t in vals[:k] if abs(t[2]) > 0.02]


def _tier(P, i):
    t, _ = CFG['获取难度'].get(P['pack'].get(i, '补充'), ['中', 0.65])
    return t


def pair_score(P, w, scale, i, j, cap=SYN_CAP):
    syn, _, _, _ = pair_synergy(P, w, i, j, scale, cap)
    return P['s'][i] + P['s'][j] + syn


def best_pair(P, w, scale, frames, cap=SYN_CAP):
    best, bi, bj = -1e9, frames[0], frames[1]
    for x in range(len(frames)):
        for y in range(x + 1, len(frames)):
            v = pair_score(P, w, scale, frames[x], frames[y], cap)
            if v > best:
                best, bi, bj = v, frames[x], frames[y]
    return best, bi, bj


def target_score(P, w, scale, q=0.9, samples=4000, cap=SYN_CAP):
    """全池随机组合的 q 分位，作为“够用”的参考线。"""
    import random
    rng = random.Random(20261208)
    G = len(P['names'])
    vals = [pair_score(P, w, scale, *rng.sample(range(G), 2), cap) for _ in range(samples)]
    vals.sort()
    return vals[min(len(vals) - 1, int(q * len(vals)))]


def refresh_plan(P, w, scale, boxes, best_total, cap=SYN_CAP, max_steps=3, samples=500):
    """返回：每框精确期望 + 连续刷 k 个最弱框的蒙特卡洛期望。"""
    import random
    names, s = P['names'], P['s']
    G = len(names)
    own = set(boxes)
    tier_w = {'极低': 0.30, '低': 0.45, '中': 0.65, '高': 0.85, '极高': 1.00}
    pool = [i for i in range(G) if i not in own]
    pw = [tier_w.get(_tier(P, i), 0.65) for i in pool]
    tot = sum(pw)
    pw = [x / tot for x in pw]

    best_v, bi, bj = best_pair(P, w, scale, boxes, cap)
    picked = {bi, bj}

    # 单框精确期望
    plan = []
    for pos, a in enumerate(boxes):
        others = [q for q in boxes if q != a]
        base_others = best_pair(P, w, scale, others, cap)[0] if len(others) >= 2 else -1e9
        ev = 0.0
        p_imp = 0.0
        for q, k in enumerate(pool):
            bk = base_others
            for j in others:
                v = pair_score(P, w, scale, k, j, cap)
                if v > bk:
                    bk = v
            ev += pw[q] * bk
            if bk > best_total + 0.05:
                p_imp += pw[q]
        plan.append(dict(box=a, pos=pos, name=names[a], cur=s[a], ev=ev,
                         gain=ev - best_total, p_improve=p_imp))
    plan.sort(key=lambda t: -t['gain'])

    # 连续刷新：按单框期望增益从高到低选要刷的框（与上面的建议口径一致）
    cand = [p['box'] for p in plan if p['box'] not in picked]
    cum = []
    rng = random.Random(20261208)
    for k in range(1, min(max_steps, len(cand)) + 1):
        target = cand[:k]
        tot_v = 0.0
        imp = 0.0
        for _ in range(samples):
            frames = list(boxes)
            for a in target:
                kk = rng.choices(pool, weights=pw, k=1)[0]
                frames[frames.index(a)] = kk
            v = best_pair(P, w, scale, frames, cap)[0]
            tot_v += v
            if v > best_total + 0.05:
                imp += 1.0
        cum.append(dict(刷=k, 期望=tot_v / samples, 增益=tot_v / samples - best_total,
                        提升概率=imp / samples, 框=[names[b] for b in target]))
    return plan, cum, (best_v, bi, bj)


# ------------------------------------------------------------------ CLI
def main():
    args = sys.argv[1:]
    as_json = '--json' in args
    audit = '--audit' in args
    pure = '--pure' in args
    top = 10
    if '--top' in args:
        k = args.index('--top')
        top = int(args[k + 1])
        del args[k:k + 2]
    max_ref = 3
    if '--refresh' in args:
        k = args.index('--refresh')
        max_ref = int(args[k + 1])
        del args[k:k + 2]
    cap = SYN_CAP
    if '--cap' in args:
        k = args.index('--cap')
        cap = float(args[k + 1])
        del args[k:k + 2]
    explain = None
    if '--explain' in args:
        k = args.index('--explain')
        explain = args[k + 1:k + 3]
        del args[k:k + 3]
    seat = 'any'
    if '--seat' in args:
        k = args.index('--seat')
        seat = str(args[k + 1]).strip()
        del args[k:k + 2]
    args = [a for a in args if not a.startswith('--')]

    P = build()
    w, scale, src = load_weights()
    if pure:
        _PURE[0] = True
        w = [0.0] * len(w)

    if audit:
        zero, sparse = [], []
        for i, n in enumerate(P['names']):
            tot = sum(P['SUP'][i]) + sum(P['DEM'][i])
            if tot < 1e-9:
                zero.append(n)
            elif tot < 0.05:
                sparse.append(n)
        print(f'武将 {len(P["names"])}：机制画像为空 {len(zero)}，近空 {len(sparse)}')
        if zero:
            print('空画像（需要补 IR/词条）：' + '、'.join(zero[:40]))
        if sparse:
            print('近空（联动基本不参与）：' + '、'.join(sparse[:40]))
        return 0

    if explain:
        idx = P['idx']
        miss = [n for n in explain if n not in idx]
        if miss:
            print('不认识的武将：' + '、'.join(miss))
            return 2
        i, j = idx[explain[0]], idx[explain[1]]
        syn, feats, pen, links = pair_synergy(P, w, i, j, scale, cap)
        rows = []
        for n, cn in enumerate(CH_NAMES):
            if abs(feats[n]) > 1e-9:
                rows.append((cn, feats[n], w[n] * feats[n]))
        rows.sort(key=lambda t: -abs(t[2]))
        out = dict(武将A=explain[0], 武将B=explain[1],
                   分A=round(P['s'][i], 2), 分B=round(P['s'][j], 2),
                   联动分=round(syn, 3), AOE误伤=round(pen, 3),
                   技能联动=[dict(贡献=wv, 规则=l, 技能A=a, 技能B=b) for wv, l, a, b in links[:8]],
                   通道=[dict(通道=a, 原始=round(b, 3), 贡献=round(c, 3)) for a, b, c in rows])
        if as_json:
            print(json.dumps(out, ensure_ascii=False, indent=1))
        else:
            print(f"{explain[0]}({out['分A']}) + {explain[1]}({out['分B']})  联动 {out['联动分']:+.2f}")
            if links:
                print('  技能级证据：')
                for wv, lb, a, b in links[:8]:
                    if a and b:
                        print(f'    {wv:+.2f}  【{a}】×【{b}】  {lb}')
                    else:
                        print(f'    {wv:+.2f}  {lb}')
            else:
                print('  技能级证据：无（只有资源层面的弱相关）')
            for a, b, c in rows:
                print(f'  {a:<8s} 原始 {b:5.3f} -> 贡献 {c:+.3f}')
        return 0

    if len(args) < 2:
        print('至少给 2 个武将。例：python -X utf8 脚本/选将引擎.py 界黄盖 华佗 ...')
        return 2
    idx = P['idx']
    names = P['names']
    miss = [n for n in args if n not in idx]
    if miss:
        print('不认识的武将：' + '、'.join(miss))
        return 2
    boxes = [idx[n] for n in args]
    top_pairs, all_pairs = choose(P, w, scale, boxes, top=top, cap=cap, seat=seat)
    best = all_pairs[0]

    sp = sorted(((-(P['s'][boxes[x]] + P['s'][boxes[y]]), x, y)
                 for x in range(len(boxes)) for y in range(x + 1, len(boxes))))[0]

    _amp_lb = next((lb for _v, lb, a, b in (best.get('links') or []) if not a), '')
    out = dict(
        模式='纯强度' if pure else '强度+联动',
        权重来源=src,
        框=[dict(位=x + 1, 武将=names[b], 分=round(P['s'][b], 2),
                定位=P['role'][b], 辅助度=round(P['support'][b], 2)) for x, b in enumerate(boxes)],
        纯强度最优=dict(A=names[boxes[sp[1]]], B=names[boxes[sp[2]]], 分=round(-sp[0], 2)),
        最优=dict(A=names[best['i']], B=names[best['j']],
                 联动=round(best['syn'], 3), 组合=round(best['total'], 2),
                 座位=[best['seat'][0], best['seat'][1]], 位置分=round(best['pos'], 2),
                 打法=(_amp_lb.split('（')[0] if _amp_lb else
                       '%s+%s' % (P['role'][best['i']], P['role'][best['j']])),
                 主因=main_reason(best, w)),
        候选=[dict(A=names[p['i']], B=names[p['j']], 联动=round(p['syn'], 3),
                 组合=round(p['total'], 2), 座位=[p['seat'][0], p['seat'][1]],
                 位置分=round(p['pos'], 2), 主因=why_list(p, w, 2)) for p in top_pairs],
    )

    plan, cum, bp = [], [], None
    if not pure:
        plan, cum, bp = refresh_plan(P, w, scale, boxes, best['total'], cap=cap, max_steps=max_ref)
        tgt = target_score(P, w, scale, 0.9)
        out['刷新'] = dict(
            参考线=round(tgt, 2),
            单框=[dict(第=p['pos'] + 1, 武将=p['name'], 当前=round(p['cur'], 2),
                      期望=round(p['ev'], 2), 增益=round(p['gain'], 2),
                      提升概率=round(p['p_improve'], 3)) for p in plan[:5]],
            连续=[dict(刷=c['刷'], 框=c['框'], 期望=round(c['期望'], 2),
                      增益=round(c['增益'], 2), 提升概率=round(c['提升概率'], 3)) for c in cum],
        )

    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    print(f"== 2v2 选将 · {'纯强度' if pure else '强度+联动'}（权重：{src}）==")
    print('框：' + '、'.join(f"{names[b]}({P['s'][b]:.2f}/{P['role'][b]})" for b in boxes))
    print()
    print(f"纯强度最优：{out['纯强度最优']['A']} + {out['纯强度最优']['B']}  {out['纯强度最优']['分']:.2f}")
    print(f"最优组合：  {out['最优']['A']}({best['seat'][0]}号位) + {names[best['j']]}({best['seat'][1]}号位)  "
          f"{out['最优']['组合']:.2f}（联动 {out['最优']['联动']:+.2f}，位置 {out['最优']['位置分']:+.2f}）")
    print(f"  打法：{out['最优']['打法']}")
    if out['最优']['主因']:
        parts = []
        for d in out['最优']['主因']:
            if '技能A' in d:
                parts.append(f"【{d['技能A']}】×【{d['技能B']}】{d['贡献']:+.2f}")
            elif '规则' in d:
                parts.append(f"{d['规则']}{d['贡献']:+.2f}")
            else:
                parts.append(f"{d['通道']}{d['贡献']:+.2f}")
        print('  主因：' + '、'.join(parts))
    if seat == 'any' and not pure:
        _alt, _ = choose(P, w, scale, boxes, top=1, cap=cap, seat='23')
        if _alt and (_alt[0]['i'], _alt[0]['j']) != (best['i'], best['j']):
            a = _alt[0]
            print(f"  若坐 2、3 号位：{names[a['i']]}({a['seat'][0]}号) + "
                  f"{names[a['j']]}({a['seat'][1]}号)  {a['total']:.2f}")
    if (out['最优']['A'], out['最优']['B']) != (out['纯强度最优']['A'], out['纯强度最优']['B']):
        print('  → 不是纯强度最优（联动或位置改变了选择）')
    print()
    print('候选：')
    for r, p in enumerate(top_pairs, 1):
        why = why_text(p, w, 2)
        mark = '  ← 最优' if r == 1 else ''
        print(f"  {r:2d}. {names[p['i']]:<6s}({p['seat'][0]}号) + {names[p['j']]:<6s}({p['seat'][1]}号) "
              f"{p['total']:6.2f}  联动{p['syn']:+.2f} 位置+{p['pos']:.2f}  {why}{mark}")
    print()
    if not pure:
        print('刷新建议（每框刷 1 次，刷掉的不再可选）：')
        for p in plan[:3]:
            if p['gain'] > 0.15:
                mark = '  ← 先刷'
            elif p['gain'] > 0.001:
                mark = '  ← 刷了不亏'
            else:
                mark = '  ← 不必刷'
            print(f"  第{p['pos'] + 1:2d}框 {p['name']:<6s} 当前{p['cur']:5.2f} → 期望 {p['ev']:5.2f} "
                  f"（{p['gain']:+.2f}，提升概率 {p['p_improve']:.0%}）{mark}")
        print()
        print('连续刷新（按单框期望增益从高到低）：')
        for c in cum:
            print(f"  刷 {c['刷']} 次（{'、'.join(c['框'])}）→ 期望 {c['期望']:5.2f}"
                  f"（{c['增益']:+.2f}，提升概率 {c['提升概率']:.0%}）")
        print(f"  参考线：全池随机组合的 90 分位 = {out['刷新']['参考线']:.2f}"
              f"（当前 {best['total']:.2f}"
              + ('，已超过' if best['total'] >= out['刷新']['参考线'] else '，低于参考线，建议刷')
              + '）')
        if cum and cum[0]['增益'] <= 0.05:
            print('  结论：刷新期望不高于当前组合，不刷。')
    return 0


if __name__ == '__main__':
    sys.exit(main())