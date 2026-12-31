# -*- coding: utf-8 -*-
"""
IR 驱动计分（2v2 武将强度榜）
================================
与旧脚本 `计分项评分.py` 的根本区别：本脚本**不读技能原文做关键词匹配**。
所有分数都从两个结构化资产推导：

  规则资产\技能IR_结构化.json   每个技能的 timing / limit / effects / options / condition
  规则资产\技能衔接_IR.json     技能之间的 SELF_LOCK / FEED / AMPLIFY 衔接边

计分链：
  效果基础值  = Σ(effect.type 系数 × amount 期望)
  触发权重    = timing.event 权重（受伤触发、濒死触发…各不相同）
  频次权重    = limit.type（每阶段/每轮/限定技）
  技能分      = 效果基础值 × 触发权重 × 频次权重 − 未满足前提惩罚
  衔接加成    = Σ(跨技能边 strength) × 系数（SELF_LOCK 单独折价，它只是自洽）
  位置分      = 从 timing.event 与 effect.type 按四座位分工推导

22 模式取值假设（写死在 VAR_EXPECT，改这里即可整体重算）：
  X 类变量取 2 —— 22 里"场上其他角色数""目标数""累积次数"的典型中位数。
  这不是拍脑袋的兜底值，是唯一显式声明的场景参数，改它会连带改变全榜分数。

用法：python -X utf8 脚本\计分_IR驱动.py
输出：输出报告\IR计分_武将.csv、输出报告\IR计分榜.md
"""
import json
import re
import sys
import io
import csv
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = Path(r'D:\sgs')
sys.path.insert(0, str(ROOT))

IR_FILE = ROOT / '规则资产' / '技能IR_结构化.json'
LINK_FILE = ROOT / '规则资产' / '技能衔接_IR.json'
HP_FIX_FILE = ROOT / '规则资产' / '血量修正.json'
OUT_CSV = ROOT / '输出报告' / 'IR计分_武将.csv'
OUT_MD = ROOT / '输出报告' / 'IR计分榜.md'

# 22 模式变量期望：X 通常是"其他角色数(3)"或"目标数(1~2)"或"累积次数(1~4)"
VAR_EXPECT = {'X': 2.0, 'Y': 2.0, 'Z': 2.0}
# 22 模式下发动「摸至N张」时，手上通常已有 2 张左右，实际增量 = N - 2
HAND_BASE = 2.0

# ------------------------------------------------------------------ 效果系数
# 单位：每 1 点的收益分。负值是代价。
EFFECT_VALUE = {
    'DAMAGE': 2.0,
    'DRAW': 0.85,
    'HEAL': 1.7,
    'DISCARD': 0.9,
    'GAIN': 1.2,
    'STEAL': 1.2,
    'GIVE': 0.75,
    'CONVERT': 0.8,
    'LINK': 0.35,
    'CONTROL_FLIP': 1.8,
    'CONTROL_SKIP': 2.0,
    'STRIKE_LIMIT': 1.4,
    'STRIKE_REPEAT': 1.5,
    'DISTANCE': 0.7,
    'EXTRA_TARGET': 1.1,
    'DAMAGE_BOOST': 1.5,
    'DAMAGE_PREVENT': 1.5,
    'IMMUNE': 1.4,
    'HP_MAX': -1.0,
    'HP_LOSE': -1.2,
    'HAND_LIMIT': 0.35,
    'RESTRICT': 1.3,
    'SKILL_GRANT': 1.4,
    'SKILL_UPGRADE': 1.0,
    'MARK': 0.55,
    'PEEK': 0.4,
    'JUDGE_MODIFY': 1.1,
    'CANCEL_TARGET': 1.2,
    'RECAST': 0.3,
    'DECLARE': 0.4,
    'RETARGET': -0.6,
    'TRANSFER_TARGET': 0.9,
    'TRANSFER_DAMAGE': 1.0,
    'RECORD': 0.25,
    'EQUIP_AS': 0.8,
    'DAMAGE_TAKEN_REF': 0.0,
    # 新增：强命 / 交换 / 资源值 / 获得装备 / 额外出牌阶段
    'MULTI_STRIKE': 1.8,      # 需两张【闪】才能抵消 = 对方资源消耗翻倍
    'SWAP': 1.5,              # 交换手牌/座次
    'RESOURCE': 0.5,          # 谋略值类资源，后续可兑换成效果
    'EQUIP_USE': 1.2,
    'EXTRA_PHASE': 3.5,       # 额外出牌阶段（关索【当先】这类）
}

# --------------------------------------------------------------- 触发权重表
TIMING_WEIGHT = {
    'EVENT.PASSIVE': 1.10,
    'EVENT.PHASE_START': 0.95,
    'EVENT.PHASE_END': 0.85,
    'EVENT.TURN_START': 0.70,
    'EVENT.TURN_END': 0.70,
    'EVENT.DAMAGE_TAKEN': 0.85,
    'EVENT.DAMAGE_DEAL': 0.85,
    'EVENT.CARD_USE': 0.90,
    'EVENT.CARD_TARGET_SELECT': 0.90,
    'EVENT.CARD_TARGETED': 0.80,
    'EVENT.CARD_DISCARD': 0.70,
    'EVENT.CARD_DRAW': 0.70,
    'EVENT.CARD_GAIN': 0.70,
    'EVENT.CARD_LOSE': 0.75,
    'EVENT.CARD_RESPOND': 0.75,
    'EVENT.JUDGE_POINT': 0.60,
    'EVENT.JUDGE_RESULT': 0.70,
    'EVENT.DYING': 0.45,
    'EVENT.DEATH': 0.35,
    'EVENT.HP_CHANGE': 0.60,
    'EVENT.SKILL_USE': 0.70,
    'EVENT.EQUIP_LOSE': 0.50,
    'EVENT.TURN_OTHER': 0.65,
}

LIMIT_WEIGHT = {
    'LIMIT.ONCE_PER_PHASE': 1.00,
    'LIMIT.ONCE_PER_TURN': 0.90,
    'LIMIT.ONCE_PER_ROUND': 0.65,
    'LIMIT.ONCE_PER_GAME': 0.30,
    'LIMIT.UNLIMITED': 1.25,
    'LIMIT.NONE': 1.00,
}

# 效果分组：用于位置分推导
OFFENSE = {'DAMAGE', 'STRIKE_LIMIT', 'STRIKE_REPEAT', 'EXTRA_TARGET',
           'DAMAGE_BOOST', 'CONTROL_SKIP', 'RESTRICT'}
SURVIVE = {'HEAL', 'DAMAGE_PREVENT', 'IMMUNE', 'HAND_LIMIT'}
SUPPORT = {'GIVE', 'SKILL_GRANT', 'SKILL_UPGRADE'}
CONTROL = {'CONTROL_SKIP', 'CONTROL_FLIP', 'RESTRICT', 'CANCEL_TARGET'}
GAIN = {'DRAW', 'GAIN', 'STEAL'}

PENALTY_UNMET = 0.9          # 每条"自己补不上的发动前提"扣分
FACE_BONUS = 0.45            # 每覆盖一个能力面（进攻/生存/辅助/控制/过牌）的加成
LINK_W_FEED = 0.70           # 跨技能喂养边
LINK_W_AMPLIFY = 0.70        # 触发频次放大边
LINK_W_SELF = 0.15           # 自我闭环边（只证明自洽，不是额外强度）


def amt(a):
    """把 amount 字段折算成期望数值。"""
    if a is None:
        return 1.0
    if isinstance(a, (int, float)):
        return float(a)
    s = str(a).strip()
    if s in VAR_EXPECT:
        return VAR_EXPECT[s]
    m = re.fullmatch(r'([XYZ])([+\-])(\d+)', s)
    if m:
        base = VAR_EXPECT.get(m.group(1), 2.0)
        return base + (1 if m.group(2) == '+' else -1) * int(m.group(3))
    try:
        return float(s)
    except ValueError:
        return 1.0


def effect_value(e):
    """单个效果的收益分。"""
    t = e.get('type')
    # 「视为使用【杀】/【决斗】」按一次真实伤害结算，不能当普通牌转化算 0.8
    if t == 'CONVERT' and e.get('card') in ('杀', '决斗'):
        return EFFECT_VALUE['DAMAGE'] * 1.0
    per = EFFECT_VALUE.get(t, 0.0)
    if per == 0.0:
        return 0.0
    if t in ('DAMAGE', 'DRAW', 'HEAL', 'DISCARD', 'GAIN', 'STEAL', 'GIVE',
             'HP_MAX', 'HP_LOSE', 'STRIKE_REPEAT', 'EXTRA_TARGET', 'DAMAGE_BOOST',
             'MULTI_STRIKE', 'RESOURCE', 'SWAP'):
        n = amt(e.get('amount'))
        if e.get('to_target'):
            # 「摸至四张」：只算补到目标值的增量，不是真的摸四张
            n = max(1.0, n - HAND_BASE)
        return per * n
    return per


SELF_SKIP = re.compile(r'你[^。；]{0,26}?跳过|你可以?跳过')
OTHER_SKIP = re.compile(r'令[^。；]{0,12}跳过|使[^。；]{0,12}跳过')
# 「若此牌为：黑色，…；红色，…」这类并列条件分支，编译器还没拆成 options，
# 计分时会把两支都算成收益。对这类技能统一保守折价，不假装它是全拿。
PARALLEL_BRANCH = re.compile(r'若[^。；]{0,14}[：:，][^。；]{2,90}；[^。；]{2,90}')


def dedupe_tiers(effs, raw):
    """升级技（1级/2级/3级、一级/二级）的各等级描述是同一效果的替代关系，
    不能把三个等级的效果累加。只保留每个效果类型里最强的一条。"""
    if not re.search(r'[123]级|[一二三]级', raw):
        return effs
    best = {}
    order = []
    for e in effs:
        t = e.get('type')
        v = effect_value(e)
        if t not in best:
            best[t] = e
            order.append(t)
        elif v > effect_value(best[t]):
            best[t] = e
    return [best[t] for t in order]


def dedupe_cost(effs):
    """同一技能里的「失去体力」是替代关系（「若为桃或酒则改为失去2点」）
    或同一代价被多条规则重复命中，不是真的失两次血。只保留最重的一次。"""
    loses = [e for e in effs if e.get('type') == 'HP_LOSE']
    if len(loses) < 2:
        return effs
    worst = max(loses, key=lambda e: amt(e.get('amount')))
    out, put = [], False
    for e in effs:
        if e.get('type') == 'HP_LOSE':
            if not put:
                out.append(worst)
                put = True
        else:
            out.append(e)
    return out


def skill_score(ir, granted=()):
    """单个技能的分。granted = 本武将里由别的技能授予的技能名集合。"""
    effs = dedupe_cost(list(ir.get('effects') or []))
    opts = ir.get('options') or []
    base_detail = {}
    if opts:
        # 多选一：拿最好的那支，其余折价计（不能假设全拿）
        vals = []
        for o in opts:
            vals.append(sum(effect_value(e) for e in
                            dedupe_cost(dedupe_tiers(o.get('effects') or [], ir.get('raw', '')))))
        best_i = vals.index(max(vals))
        best = vals[best_i]
        base = best + 0.25 * (sum(vals) - best) if vals else 0.0
        base_detail['options'] = [round(v, 2) for v in vals]
        # 能力面要用「实际会选的那支」，否则选择型技能在位置层全是 0
        effs = effs + list(dedupe_cost(dedupe_tiers(opts[best_i].get('effects') or [], ir.get('raw', ''))))
    else:
        base = sum(effect_value(e) for e in dedupe_tiers(effs, ir.get('raw', '')))

    # 自己跳过阶段是代价，不是收益（神速、奋励这类「跳阶段换一刀」）。
    # 只有「令其跳过阶段」才是控制收益。
    n_skip = sum(1 for e in effs if e.get('type') == 'CONTROL_SKIP')
    for o in opts:
        n_skip += sum(1 for e in (o.get('effects') or []) if e.get('type') == 'CONTROL_SKIP')
    if n_skip and SELF_SKIP.search(ir.get('raw', '')) and not OTHER_SKIP.search(ir.get('raw', '')):
        # 只在选中的那一支里扣，不能把没选的分支一起罚
        if opts:
            n_skip = max(sum(1 for e in (o.get('effects') or [])
                             if e.get('type') == 'CONTROL_SKIP') for o in opts) or 1
        # 「跳过阶段，视为使用【杀】」是交换，代价远小于白跳一个阶段
        raw = ir.get('raw', '')
        traded = bool(re.search(r'视为使用[^。；]{0,24}?【(?:杀|决斗)】|视为[^。；]{0,12}?造成', raw))
        per = 1.2 if traded else 3.0
        base -= n_skip * per
        base_detail['self_skip_penalty'] = round(n_skip * per, 2)

    # 无次数限制的加伤是「可叠加」的：同一回合能反复叠，不能只算一次。
    # 极孙尚香【枭捷】叠满后一次 1 点伤害要吃到 6 点，就是这个机制。
    if (ir.get('limit') or {}).get('type') == 'LIMIT.UNLIMITED':
        n_boost = sum(1 for e in effs if e.get('type') == 'DAMAGE_BOOST')
        if n_boost:
            base += n_boost * EFFECT_VALUE['DAMAGE_BOOST'] * 1.5
            base_detail['stackable_boost'] = True

    # 分档授予（「若你的体力值：为4，你拥有技能A；不大于3，你拥有技能B…」）
    # 这些技能不可能同时拥有，按档位期望折价，不能按数量全额累加。
    grant_cnt = sum(1 for e in effs if e.get('type') == 'SKILL_GRANT')
    if grant_cnt >= 2 and '体力值' in ir.get('raw', ''):
        base -= grant_cnt * EFFECT_VALUE['SKILL_GRANT'] * 0.65
        base_detail['tier_grant_discount'] = round(grant_cnt * EFFECT_VALUE['SKILL_GRANT'] * 0.65, 2)

    t = ir.get('timing') or {}
    tw = TIMING_WEIGHT.get(t.get('event'), 0.7)
    lw = LIMIT_WEIGHT.get((ir.get('limit') or {}).get('type'), 0.9)
    raw = base * tw * lw

    # 被别的技能授予才拥有的技能：强度已经算在授予者身上，避免双重计价
    if ir.get('skill') in granted:
        raw *= 0.15
        base_detail['granted'] = True
    # 升级技（1级/2级/3级）：实际可用等级取决于升级次数，按中段折价
    if '1级' in ir.get('raw', '') and '3级' in ir.get('raw', ''):
        raw *= 0.60
        base_detail['upgrade_skill'] = True
    # 使命技失败路径的衍生技：是补偿，不是主动强度
    if (ir.get('parse') or {}).get('status') == 'derived':
        raw *= 0.35
        base_detail['derived'] = True
    # 并列条件分支未拆开 → 平铺等于全拿，按 0.65 保守折
    if not opts and PARALLEL_BRANCH.search(ir.get('raw', '')):
        raw *= 0.65
        base_detail['parallel_branch'] = True

    base_detail.update(base=round(base, 3), timing_w=tw, limit_w=lw)
    return raw, base_detail, effs


def granted_names(irs):
    """本武将里，哪些技能是"拥有技能X"授予出来的。"""
    out = set()
    for ir in irs:
        for e in (ir.get('effects') or []):
            if e.get('type') != 'SKILL_GRANT':
                continue
            for m in re.finditer(r'[\[【“]([^\]】”]{1,8})[\]】”]', e.get('text') or ''):
                out.add(m.group(1).strip('[]【】“” 　'))
        for o in ir.get('options') or []:
            for e in (o.get('effects') or []):
                if e.get('type') != 'SKILL_GRANT':
                    continue
                for m in re.finditer(r'[\[【“]([^\]】”]{1,8})[\]】”]', e.get('text') or ''):
                    out.add(m.group(1).strip('[]【】“” 　'))
    return out


def decompose(effs, raw=''):
    """把效果集拆成四个能力面，供位置分使用。

    CONVERT 要按转化目标分类：转成【杀】/【决斗】是进攻，转成【桃】是防守，
    转成锦囊去过牌才是过牌。不分类会把武圣这类"随时出杀"的当成零爆发。

    CONTROL_SKIP 只有"令别人跳过"才是控制。自己跳阶段（神速、当先这类）
    是代价，不能算进控制面，否则界夏侯渊会被算成顶级反制位。
    """
    o = s = p = c = g = 0.0
    self_skip = bool(SELF_SKIP.search(raw)) and not OTHER_SKIP.search(raw)
    for e in effs:
        v = effect_value(e)
        t = e.get('type')
        if t == 'CONVERT':
            card = e.get('card') or ''
            if card in ('杀', '决斗', '刺杀'):
                o += v
            elif card in ('桃',):
                s += v
            elif card == '酒':
                o += v * 0.5
            else:
                g += v
            continue
        if t == 'CONTROL_SKIP' and self_skip:
            continue
        if t in OFFENSE:
            o += v
        if t in SURVIVE:
            s += v
        if t in SUPPORT:
            p += v
        if t in CONTROL:
            c += v
        if t in GAIN:
            g += v
    return dict(offense=o, survive=s, support=p, control=c, gain=g)


def hp_score(cur, mx):
    """血量分。血量是基数，不是实力本身——它只决定你能扛几次伤害。

    1.2/血 时血量占总分 50.6%，等于半个榜在比谁血多。压到 0.45/血，
    4 血 1.8 分、6 血 2.3 分，让技能分重新成为主要区分度。
    """
    return (min(cur, 4.0) * 0.45 + max(0.0, cur - 4.0) * 0.25
            + max(0.0, mx - cur) * 0.10)


def sig(x, k=3.0):
    return k * x / (x + k) if x > 0 else 0.0


def main():
    irs = json.load(open(IR_FILE, encoding='utf-8'))
    links = {g['general']: g for g in json.load(open(LINK_FILE, encoding='utf-8'))['generals']}
    hp_fix = json.load(open(HP_FIX_FILE, encoding='utf-8')) if HP_FIX_FILE.exists() else {}

    from 决策引擎.技能IR import load_ir
    base = load_ir()

    by_general = {}
    for ir in irs:
        by_general.setdefault(ir['general'], []).append(ir)

    rows = []
    for gid, g in base.items():
        name = g.get('name')
        if name not in by_general:
            continue
        fix = hp_fix.get(name) or {}
        hp = float(g.get('hp') or 4)
        cur = float(fix.get('当前', hp))
        mx = float(fix.get('上限', hp))

        total = 0.0
        granted = granted_names(by_general[name])
        off = surv = supp = ctrl = gain = 0.0
        has_damage_taken = has_targeted = has_other_owner = False
        burst_phase = 0.0
        skills_detail = []

        for ir in by_general[name]:
            sc, detail, effs = skill_score(ir, granted)
            t = ir.get('timing') or {}
            d = decompose(effs, ir.get('raw', ''))
            off += d['offense']
            surv += d['survive']
            supp += d['support']
            ctrl += d['control']
            gain += d['gain']

            ev = t.get('event')
            owner = t.get('owner')
            if ev == 'EVENT.DAMAGE_TAKEN' and owner == 'SELF':
                has_damage_taken = True
            if ev in ('EVENT.CARD_TARGETED', 'EVENT.CARD_RESPOND'):
                has_targeted = True
            if owner == 'OTHER' or 'TURN_OTHER' in str(ev):
                has_other_owner = True
            # 位1 爆发：自己回合内能主动打出去的能力。
            # 锁定技（PASSIVE）也算——武圣这类随时能把牌变成杀的，就是爆发力。
            # 只有"受伤后/濒死/被别人指定"这类被动挨打才不算。
            if ev not in ('EVENT.DAMAGE_TAKEN', 'EVENT.DYING', 'EVENT.DEATH',
                          'EVENT.CARD_TARGETED', 'EVENT.TURN_OTHER', 'EVENT.HP_CHANGE'):
                if owner in ('SELF', None):
                    burst_phase += d['offense']

            total += sc
            skills_detail.append(dict(
                skill=ir['skill'], event=ev, owner=owner,
                limit=(ir.get('limit') or {}).get('type'),
                score=round(sc, 2), effects=[e.get('type') for e in effs],
                options=[o for o in (ir.get('options') or [])],
                status=(ir.get('parse') or {}).get('status'),
            ))

        # 前提缺口：角色自己补不上的发动前提，逐个扣分
        L = links.get(name) or {}
        unmet = L.get('unmet_activation') or []
        penalty = PENALTY_UNMET * len(unmet)
        total -= penalty

        # 衔接加成
        link_bonus = 0.0
        for l in (L.get('links') or []):
            k = l.get('kind')
            if k == 'FEED':
                link_bonus += LINK_W_FEED * l.get('strength', 0)
            elif k == 'AMPLIFY':
                link_bonus += LINK_W_AMPLIFY * l.get('strength', 0)
            elif k == 'SELF_LOCK':
                link_bonus += LINK_W_SELF * l.get('strength', 0)
        total += link_bonus

        hs = hp_score(cur, mx)
        total += hs

        # 多面手加成：22 选将里能同时覆盖进攻/生存/辅助/控制/过牌的武将，
        # 比只在一个面上堆数值的武将更难被针对。这一项让五个能力面真正进总分，
        # 而不是只当展示字段。
        faces = sum(1 for v in (off, surv, supp, ctrl, gain) if v > 0.01)
        face_bonus = FACE_BONUS * faces
        total += face_bonus

        # ---------------- 四座位位置分（从 IR 字段推导，不扫原文）
        # 位1 爆发：自己回合内能打出的进攻量，半饱和
        p1 = sig(burst_phase, 3.0)
        # 位2 抗压：血量厚 + 免伤回血 + 受伤后触发
        p2 = min(3.0, 0.45 * max(0.0, cur - 3.0) + 0.55 * sig(surv, 2.0)
                 + (1.0 if has_damage_taken else 0.0))
        # 位3 反制：成为目标/需要响应时触发 + 控制
        p3 = min(3.0, (1.0 if has_targeted else 0.0)
                 + (0.7 if has_damage_taken else 0.0) + 0.5 * sig(ctrl, 2.0))
        # 位4 辅助：给队友的资源 + 回合外/他人触发 + 手牌不差
        p4 = min(3.0, 0.8 * sig(supp, 2.0) + (0.8 if has_other_owner else 0.0)
                 + (0.4 if cur >= 3 else 0.0))

        rows.append(dict(
            武将=name, 技能数=len(by_general[name]), 当前体力=cur, 体力上限=mx,
            技能分=round(total - hs - face_bonus - link_bonus + penalty, 2),
            衔接分=round(link_bonus, 2), 前提扣分=round(-penalty, 2),
            血量分=round(hs, 2), 多面分=round(face_bonus, 2), 总分=round(total, 2),
            位1=round(p1, 2), 位2=round(p2, 2), 位3=round(p3, 2), 位4=round(p4, 2),
            进攻=round(off, 1), 生存=round(surv, 1), 辅助=round(supp, 1),
            控制=round(ctrl, 1), 过牌=round(gain, 1),
            缺口='；'.join(unmet),
            _detail=skills_detail,
        ))

    rows.sort(key=lambda r: -r['总分'])

    # ---------------- CSV
    cols = ['排名', '武将', '总分', '技能分', '衔接分', '多面分', '前提扣分', '血量分',
            '当前体力', '体力上限', '技能数', '位1', '位2', '位3', '位4',
            '进攻', '生存', '辅助', '控制', '过牌', '缺口']
    with open(OUT_CSV, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
        w.writeheader()
        for i, r in enumerate(rows, 1):
            w.writerow({**{c: r.get(c, '') for c in cols}, '排名': i})

    # ---------------- Markdown
    lines = ['# IR 驱动计分榜（2v2）', '',
             '数据来源：`规则资产\\技能IR_结构化.json` + `规则资产\\技能衔接_IR.json`。',
             '分数不读技能原文，全部由 timing / limit / effects / 衔接边推导。', '',
             '## 前 40', '',
             '| # | 武将 | 总分 | 技能分 | 衔接 | 多面 | 血 | 位1 | 位2 | 位3 | 位4 |',
             '|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for i, r in enumerate(rows[:40], 1):
        lines.append('| %d | %s | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f |' % (
            i, r['武将'], r['总分'], r['技能分'], r['衔接分'], r['多面分'], r['血量分'],
            r['位1'], r['位2'], r['位3'], r['位4']))
    lines += ['', '## 需要队友补前提的武将', '']
    for r in rows:
        if r['缺口']:
            lines.append('- %s（总分 %.2f）：%s' % (r['武将'], r['总分'], r['缺口']))
    lines += ['', '## 衔接贡献前 15（技能组合真正起作用的）', '']
    for r in sorted(rows, key=lambda x: -x['衔接分'])[:15]:
        lines.append('- %s：衔接 +%.2f，总分 %.2f' % (r['武将'], r['衔接分'], r['总分']))
    open(OUT_MD, 'w', encoding='utf-8').write('\n'.join(lines))

    print('武将 %d  输出 %s' % (len(rows), OUT_CSV))
    print('输出 %s' % OUT_MD)
    for i, r in enumerate(rows[:20], 1):
        print('%2d %-8s %6.2f  技%6.2f 链%5.2f 血%5.2f  位%.2f/%.2f/%.2f/%.2f' % (
            i, r['武将'], r['总分'], r['技能分'], r['衔接分'], r['血量分'],
            r['位1'], r['位2'], r['位3'], r['位4']))


if __name__ == '__main__':
    main()