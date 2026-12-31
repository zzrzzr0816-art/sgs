# -*- coding: utf-8 -*-
"""2v2 组合评分：单将强度 + 词条契合 + 选将模拟。

思路：
  队伍分 V(i,j) = s_i + s_j + C_ij
  s  来自 计分项_武将汇总.csv（22 项计分，含血量分）
  C  由 技能单位拆解.csv 的 24 个单位 -> 13 类资源 -> 供给/需求/争抢/冗余 计算
  选将模拟：每位置 5 框、同队共享 10 框、每框刷新 1 次，比较四种选将策略

输入：
  输出报告/计分项_武将汇总.csv
  输出报告/技能单位拆解.csv
  输出报告/技能IR_353.json
  规则资产/2v2_评分参数.json
输出：
  输出报告/2v2_强度_353.csv
  输出报告/2v2_组合_353x353.csv
  输出报告/2v2_组合_前100.md
  输出报告/2v2_选将期望.json
  输出报告/2v2组合评分.xlsx
  输出报告/2v2_契合热图.png
"""
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '输出报告'
ASSET = ROOT / '规则资产'

CFG = json.loads((ASSET / '2v2_评分参数.json').read_text(encoding='utf-8'))
RES = CFG['资源维度']
RI = {r: i for i, r in enumerate(RES)}
R = len(RES)


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- 载入
rows = list(csv.DictReader(open(REPORT / '计分项_武将汇总.csv', encoding='utf-8-sig')))
NAMES = [r['武将'] for r in rows]
IDX = {n: i for i, n in enumerate(NAMES)}
G = len(NAMES)
S_RAW = np.array([float(r['总分']) for r in rows])
HP = np.array([float(r['体力上限']) for r in rows])

SOURCE = '计分项'
if '--source' in sys.argv:
    SOURCE = sys.argv[sys.argv.index('--source') + 1]
if SOURCE == '位置模型':
    _pos = {r['name']: float(r['avg']) for r in
            csv.DictReader(open(REPORT / 'IR位置预测_353.csv', encoding='utf-8-sig'))}
    _v = np.array([_pos.get(n, np.nan) for n in NAMES])
    _v = np.where(np.isnan(_v), np.nanmedian(_v), _v)
    S = (_v - _v.mean()) / _v.std() * S_RAW.std() + S_RAW.mean()
    log('强度来源：位置模型（缩放到与计分项同分布）')
else:
    S = S_RAW
SUF = '' if SOURCE == '计分项' else '_位置模型'

# 词条单位（长表：技能 x 单位），剔除非资源单位
units = {}
for r in csv.DictReader(open(REPORT / '技能单位拆解.csv', encoding='utf-8-sig')):
    u = r['单位']
    if u in ('基础血量', '发动难度', '其他'):
        continue
    if r['武将'] not in IDX:
        continue
    units.setdefault(r['武将'], {})
    units[r['武将']][u] = units[r['武将']].get(u, 0.0) + abs(float(r['小计']))

# IR 机制标签 + 扩展包
ir = json.loads((REPORT / '技能IR_353.json').read_text(encoding='utf-8'))
pack_of = {}
tag = {t: np.zeros(G) for t in ('judge', 'top_control', 'protect', 'mark', 'hp_loss', 'heal')}
ir_effect = {}
for g in ir:
    gid = g.get('name')
    if gid not in IDX:
        continue
    i = IDX[gid]
    pack_of[i] = g['id'].rsplit('/', 1)[0].split('/')[0]
    eff = {}
    for sk in g.get('skills') or []:
        for e in sk.get('effects') or []:
            t = e.get('type')
            if t:
                eff[t] = eff.get(t, 0) + 1
    ir_effect[i] = eff
    tag['judge'][i] = 1.0 if eff.get('judge') else 0.0
    tag['top_control'][i] = 1.0 if eff.get('top_control') else 0.0
    tag['protect'][i] = 1.0 if eff.get('protect') else 0.0
    tag['mark'][i] = 1.0 if eff.get('mark') else 0.0
    tag['hp_loss'][i] = 1.0 if eff.get('hp_loss') else 0.0
    tag['heal'][i] = 1.0 if eff.get('heal') else 0.0


def sat(x):
    """边际递减：0->0, 1->0.67, 2->1.0, 4->1.33"""
    return x / (1.0 + x / 2.0)


# ---------------------------------------------------------------- 资源向量
P = np.zeros((G, R))
N = np.zeros((G, R))
for g, ud in units.items():
    i = IDX[g]
    for u, x in ud.items():
        xs = sat(x)
        for res, w in CFG['单位供给'].get(u, {}).items():
            P[i, RI[res]] += xs * w
        for res, w in CFG['单位需求'].get(u, {}).items():
            N[i, RI[res]] += xs * w
# 按体量归一，让契合度反映“接口形状”而不是技能数量
P = P / (1.0 + P.sum(axis=1, keepdims=True))
N = N / (1.0 + N.sum(axis=1, keepdims=True))


def outer(a, b):
    return np.outer(a, b)


# ---------------------------------------------------------------- 契合度
C = np.zeros((G, G))
contrib = []  # (name, matrix) 用于解释

for a, b, w, why in CFG['资源协同']:
    m = w * (outer(P[:, RI[a]], N[:, RI[b]]) + outer(P[:, RI[b]], N[:, RI[a]]))
    C += m
    contrib.append((f'协同:{a}->{b}', m))

for r, w, why in CFG['资源争抢']:
    m = w * outer(N[:, RI[r]], N[:, RI[r]])
    C += m
    contrib.append((f'争抢:{r}', m))

for r, w, why in CFG['资源冗余']:
    m = w * np.minimum.outer(P[:, RI[r]], P[:, RI[r]])
    C += m
    contrib.append((f'冗余:{r}', m))

# 组合加成（用单位强度/IR 标签，连续值避免“有/无”造成的并列）
def unit_mag(name, u):
    return sat(units.get(name, {}).get(u, 0.0))


self_harm = np.array([unit_mag(n, '自损体力') for n in NAMES])
heal = np.maximum(np.array([unit_mag(n, '回血') for n in NAMES]), tag['heal'])
extra_phase = np.array([unit_mag(n, '额外出牌阶段') for n in NAMES])
multi_atk = np.array([unit_mag(n, '多刀/额外目标') for n in NAMES])
mark = np.maximum(np.array([unit_mag(n, '装备/标记') for n in NAMES]), tag['mark'])

bonus_defs = [
    ('加成:卖血+回血', 0.40, outer(self_harm, heal) + outer(heal, self_harm)),
    ('加成:判定+控顶', 0.30, outer(tag['judge'], tag['top_control']) + outer(tag['top_control'], tag['judge'])),
    ('加成:额外阶段+多刀', 0.40, outer(extra_phase, multi_atk) + outer(multi_atk, extra_phase)),
    ('加成:双标记', 0.10, outer(mark, mark)),
]
for name, w, base in bonus_defs:
    m = w * base
    C += m
    contrib.append((name, m))

# 残差化：先扣“强度体量”的线性影响，再扣每将的平均契合（双向固定效应）
# 这样 C 只保留“超出两将各自平均水平的额外协同”，单走分不会被强度系统性带偏。
iu = np.triu_indices(G, 1)
raw_full = C.copy()
np.fill_diagonal(raw_full, np.nan)
mu = np.nanmean(raw_full)
R = raw_full - mu
a = np.zeros(G)
for _ in range(200):
    a_new = np.nanmean(R - a[None, :], axis=1)
    if np.max(np.abs(a_new - a)) < 1e-9:
        a = a_new
        break
    a = a_new
E = R - a[:, None] - a[None, :]
raw = E[iu]
x1 = (S[:, None] + S[None, :])[iu]
log(f'契合度对强度的相关：原始 r={np.corrcoef(x1, C[iu])[0, 1]:+.3f} -> 残差 r={np.corrcoef(x1, raw)[0, 1]:+.3f}')
log(f'每将平均契合残差 max|mean|={np.nanmax(np.abs(np.nanmean(E, axis=1))):.6f}')

# 以 0 为中心 + 秩正态化（只保序，避免长尾/封顶并列）
from scipy.stats import norm as _norm

n_pairs = len(raw)
r = np.empty(n_pairs)
r[np.argsort(raw)] = np.arange(n_pairs)
target_sd = CFG['契合度标定']['目标标准差']
z = _norm.ppf((r + 0.5) / n_pairs) * target_sd
C = np.zeros((G, G))
C[iu] = z
C = C + C.T
np.fill_diagonal(C, 0.0)

# 秩正态化后再去一次每将均值，保证“平均契合=0”，单走分=单将分（纯强度排序）
M = C.copy()
np.fill_diagonal(M, np.nan)
mu2 = np.nanmean(M)
R2 = M - mu2
a2 = np.zeros(G)
for _ in range(200):
    a2_new = np.nanmean(R2 - a2[None, :], axis=1)
    if np.max(np.abs(a2_new - a2)) < 1e-9:
        a2 = a2_new
        break
    a2 = a2_new
E2 = np.nan_to_num(R2 - a2[:, None] - a2[None, :], nan=0.0)
C = E2 * (target_sd / E2[iu].std())
np.fill_diagonal(C, 0.0)
C = 0.5 * (C + C.T)
soft_cap = float(CFG['契合度标定'].get('封顶', 3.0))
C = soft_cap * np.tanh(C / soft_cap)

V = S[:, None] + S[None, :] + C
np.fill_diagonal(V, 0.0)

log(f'武将 {G}，单将分 {S.min():.2f}-{S.max():.2f} sd={S.std():.2f}')
log(f'契合度 sd={C[iu].std():.3f} 范围 {C[iu].min():.2f}~{C[iu].max():.2f}')


# ---------------------------------------------------------------- 定位
arch_scores = {}
for label, us in CFG['定位分'].items():
    v = np.zeros(G)
    for n in NAMES:
        v[IDX[n]] = sum(units.get(n, {}).get(u, 0.0) for u in us)
    arch_scores[label] = v
arch_mat = np.vstack([arch_scores[k] for k in CFG['定位分']])
arch_mat = arch_mat / np.maximum(arch_mat.max(axis=1, keepdims=True), 1e-9)
arch_labels = list(CFG['定位分'])
ARCH = []
for i in range(G):
    j = int(np.argmax(arch_mat[:, i]))
    ARCH.append(arch_labels[j] if arch_mat[j, i] >= 0.12 else '均衡')

# 双强判定：单将分前 20%
strong_cut = np.percentile(S, 80)
support_score = arch_mat[arch_labels.index('辅助')] if '辅助' in arch_labels else np.zeros(G)
pos = support_score[support_score > 0]
support_cut = np.percentile(pos, 60) if pos.size else 1e9
IS_STRONG = S >= strong_cut
IS_SUPPORT = support_score >= support_cut


def pair_type(i, j):
    a, b = IS_STRONG[i], IS_STRONG[j]
    if a and b:
        return '双强'
    if (a or b) and (IS_SUPPORT[i] or IS_SUPPORT[j]):
        return '单核+辅助'
    if a or b:
        return '单核+搭配'
    if IS_SUPPORT[i] and IS_SUPPORT[j]:
        return '双辅助'
    return '常规'


# ---------------------------------------------------------------- 单将指标
mean_c = np.array([(C[i].sum()) / (G - 1) for i in range(G)])
row_sd = np.array([np.delete(C[i], i).std() for i in range(G)])
C_masked = C.copy()
np.fill_diagonal(C_masked, -1e9)
max_c = C_masked.max(axis=1)
best_partner = C_masked.argmax(axis=1)
dep = max_c - mean_c
versatile = np.array([np.mean(C[i] >= 0.25) for i in range(G)])
solo = S + mean_c

# 持有权重
own_w = np.zeros(G)
own_tier = []
for i in range(G):
    p = pack_of.get(i, '补充')
    tier, w = CFG['获取难度'].get(p, ['中', 0.65])
    own_w[i] = w
    own_tier.append(tier)


# ---------------------------------------------------------------- 输出表 1：强度榜
order = np.argsort(-solo)
rank = np.empty(G, dtype=int)
rank[order] = np.arange(1, G + 1)


def top_contrib(i, j, k=2):
    items = [(name, m[i, j]) for name, m in contrib]
    items.sort(key=lambda t: -abs(t[1]))
    return items[:k]


strength_rows = []
for i in order:
    j = int(best_partner[i])
    strength_rows.append({
        '排名': int(rank[i]),
        '武将': NAMES[i],
        '单将分': round(float(S[i]), 2),
        '单走分': round(float(solo[i]), 2),
        '定位': ARCH[i],
        '持有档': own_tier[i],
        '平均契合': round(float(mean_c[i]), 2),
        '契合波动': round(float(row_sd[i]), 2),
        '最佳搭档': NAMES[j],
        '最佳组合分': round(float(S[i] + S[j] + C[i, j]), 2),
        '搭档依赖': round(float(dep[i]), 2),
        '百搭度': round(float(versatile[i]), 2),
    })
with open(REPORT / f'2v2_强度_353{SUF}.csv', 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(strength_rows[0]))
    w.writeheader()
    w.writerows(strength_rows)

# ---------------------------------------------------------------- 输出表 2：全量组合
combo_path = REPORT / f'2v2_组合_353x353{SUF}.csv'
p99 = float(np.percentile(V[iu], 99))
n = 0
with open(combo_path, 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['武将A', '武将B', '分A', '分B', '契合', '组合分', '类型', '建议'])
    for i in range(G):
        for j in range(i + 1, G):
            t = pair_type(i, j)
            v = V[i, j]
            if t == '双强':
                advice = '双强压阵'
            elif t == '单核+辅助':
                advice = '强将配辅'
            elif t == '双辅助':
                advice = '缺输出，慎选'
            elif v >= p99:
                advice = '契合补强'
            else:
                advice = ''
            w.writerow([NAMES[i], NAMES[j], round(float(S[i]), 2), round(float(S[j]), 2),
                        round(float(C[i, j]), 2), round(float(v), 2), t, advice])
            n += 1
log(f'组合表 {n} 行 -> {combo_path.name}')

# ---------------------------------------------------------------- 输出表 3：前 100
combo_idx = sorted(iu[0] * G + iu[1], key=lambda k: -V.flat[k])[:100]
lines = ['# 2v2 组合前 100（按组合分）', '',
         '> 组合分 = 单将分 + 单将分 + 契合度。契合度已做残差化与秩正态化（sd≈0.7），强度主导；',
         '> “主因”是命中的协同规则名，规则原始权重经秩正态化后不再直接等于契合分。', '']
for r, k in enumerate(combo_idx, 1):
    i, j = divmod(int(k), G)
    if i > j:
        i, j = j, i
    t = pair_type(i, j)
    why = '、'.join(name.split(':')[1] for name, val in top_contrib(i, j, 2) if abs(val) > 0.05)
    lines.append(f'{r}. **{NAMES[i]} + {NAMES[j]}** '
                 f'（{S[i]:.2f}+{S[j]:.2f}，契合 {C[i, j]:+.2f}）→ {V[i, j]:.2f}｜{t}'
                 + (f'｜{why}' if why else ''))
(REPORT / f'2v2_组合_前100{SUF}.md').write_text('\n'.join(lines), encoding='utf-8')
log('前100 -> 2v2_组合_前100.md')

# ---------------------------------------------------------------- 选将模拟
dcfg = CFG['选将']
B = int(dcfg['模拟局数'])
BOXES = int(dcfg['每座位框数']) * 2  # 同队共享 10 框
TAU = float(dcfg['胜率斜率'])
P_THRESH = float(dcfg['刷新阈值'])
rng = np.random.default_rng(20261208)
p_pool = own_w / own_w.sum()


def draw_ten(prob, exclude=None):
    while True:
        idx = rng.choice(G, size=BOXES, replace=False, p=prob)
        if exclude is None:
            return idx
        if not set(idx.tolist()) & set(exclude.tolist()):
            return idx


def pair_value(cand, strategy):
    """cand: (B,10) -> (B,) 队伍分"""
    Vc = V[cand[:, :, None], cand[:, None, :]]
    same = cand[:, :, None] == cand[:, None, :]
    Vc = np.where(same, -1e9, Vc)
    if strategy == 'V':
        return Vc.max(axis=(1, 2))
    if strategy == 'S':
        Sc = S[cand][:, :, None] + S[cand][:, None, :]
        Sc = np.where(same, -1e9, Sc)
        return Sc.max(axis=(1, 2))
    if strategy == 'C':
        Cc = np.where(same, -1e9, C[cand[:, :, None], cand[:, None, :]])
        return Cc.max(axis=(1, 2))
    if strategy == 'carry':
        # 先拿单将分最高的，再给它配最优搭档
        first = np.argmax(S[cand], axis=1)
        fi = cand[np.arange(B), first]
        vv = np.take_along_axis(V[fi], cand, axis=1)   # (B,10)
        vv[np.arange(B), first] = -1e9
        return vv.max(axis=1)
    raise ValueError(strategy)


LOG_P = np.log(p_pool)


def _topk(keys):
    idx = np.argpartition(-keys, BOXES, axis=1)[:, :BOXES]
    return idx.astype(np.int64)


def draw_boxes():
    """Gumbel top-k：按持有权重无放回抽 10 框；对方从剩余池再抽 10 框。"""
    ours = _topk(rng.gumbel(size=(B, G)) + LOG_P)
    keys2 = rng.gumbel(size=(B, G)) + LOG_P
    np.put_along_axis(keys2, ours, -1e9, axis=1)
    theirs = _topk(keys2)
    return ours, theirs


BOX_OURS, BOX_THEIRS = draw_boxes()


def draft(strategy, refresh=True):
    ours = BOX_OURS.copy()
    theirs = BOX_THEIRS

    base = np.ravel(pair_value(ours, strategy))
    if refresh:
        for b in range(BOXES):
            repl = rng.choice(G, size=B)
            cand = ours.copy()
            cand[:, b] = repl
            val = np.ravel(pair_value(cand, strategy))
            better = val > base + P_THRESH
            rows = np.flatnonzero(better)
            if rows.size:
                ours[rows, b] = repl[rows]
                base[rows] = val[rows]
    return base, theirs


STRATS = ['V', 'S', 'carry', 'C']
STRAT_NAME = {'V': '强度+契合', 'S': '纯强度', 'carry': '单核带辅', 'C': '纯契合'}
res = {}
for st in STRATS:
    res[st], _ = draft(st, refresh=True)

# 交叉胜率：我方策略 A vs 对方策略 B
sig = lambda d: 1.0 / (1.0 + np.exp(-d / TAU))
win = {}
for a in STRATS:
    for b in STRATS:
        win[f'{a}vs{b}'] = float(np.mean(sig(res[a] - res[b])))

# 刷新收益
res_noref = {}
for st in STRATS:
    res_noref[st], _ = draft(st, refresh=False)

summary = {
    '模拟局数': B,
    '策略期望组合分': {STRAT_NAME[k]: round(float(res[k].mean()), 3) for k in STRATS},
    '策略均值标准误': {STRAT_NAME[k]: round(float(res[k].std(ddof=1) / math.sqrt(B)), 3) for k in STRATS},
    '刷新收益': {STRAT_NAME[k]: round(float(res[k].mean() - res_noref[k].mean()), 3) for k in STRATS},
    '交叉胜率': {f'{STRAT_NAME[a]} vs {STRAT_NAME[b]}': round(win[f'{a}vs{b}'], 3)
               for a in STRATS for b in STRATS},
    '说明': '同一批初始 10 框下比较四种选将策略；交叉胜率用 σ(Δ/斜率) 折算，仅作策略相对比较。',
}
(REPORT / f'2v2_选将期望{SUF}.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
log(json.dumps(summary['策略期望组合分'], ensure_ascii=False))
log(json.dumps(summary['刷新收益'], ensure_ascii=False))

# ---------------------------------------------------------------- xlsx
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment
from openpyxl.utils import get_column_letter

wb = Workbook()
ws = wb.active
ws.title = '说明'
notes = [
    (f'2v2 组合评分 v1（强度来源：{SOURCE}）', True),
    ('', False),
    ('组合分 = 单将分(卡A) + 单将分(卡B) + 契合度', False),
    (f'单将分来源：{SOURCE}；计分项=22 项计分+血量分，位置模型=旧四位置 Ridge 均值缩放到同分布', False),
    ('契合度：24 个单位 -> 13 类资源 -> 供给/需求/争抢/冗余 -> 扣强度与每将平均（双向固定效应）-> 秩正态化 sd≈0.7', False),
    ('契合度只保序，不是牌数；数值是“超出两将平均配合水平”的相对分位', False),
    ('选将规则：每位置 5 框、同队共享 10 框、每框可刷新 1 次、刷掉的不能再选', False),
    ('', False),
    ('参数页可改：资源权重、获取难度、选将参数；改完重跑 python -X utf8 脚本\\组合评分_2v2.py', False),
    ('', False),
    ('已实现的判断', True),
    ('1. 强度主导：契合度标准差只有单将分的 1/4，且与强度残差化为 0 相关', False),
    ('2. 允许单走：单走分 = 单将分 + 平均契合，平均契合对每将都是 0，单走即纯强度', False),
    ('3. 允许双强：双强不扣分，选中概率高时优于“为契合选弱将”', False),
    ('4. 低持有强将单独标注持有档，只影响出场概率，不影响强度排名', False),
    ('', False),
    ('未解决', True),
    ('1. 发动次数仍是权重，不是概率', False),
    ('2. 标记只按“有/无”处理，未区分纯标记/计数标记', False),
    ('3. 牌堆数量未并入', False),
    ('4. 座位/位置效应未建模（组合分与座位无关）', False),
    ('5. 契合权重是规则初版，未经对局数据校准', False),
    ('6. 词条覆盖不足：58 个技能没有资源单位，杀伤害/AOE/强命/给牌 极少，验证见 2v2组合评分_说明.md', False),
    ('7. 1v1 排位档位表不能用于 2v2（两套强度源分开）；本表用于 2v2', False),
    ('8. 计分项本轮修正：多选一按“单次最优分支（随机取期望）× 发动次数”，不按分支数除权；徐荣 13.55 > 庞德公 11.15', False),
]
for r, (text, bold) in enumerate(notes, 1):
    c = ws.cell(row=r, column=1, value=text)
    if bold:
        c.font = Font(bold=True, size=12)
ws.column_dimensions['A'].width = 100

ws2 = wb.create_sheet('参数')
ws2.append(['项目', '值'])
for k in ('资源维度',):
    ws2.append([k, '、'.join(CFG[k])])
ws2.append(['契合度目标标准差', CFG['契合度标定']['目标标准差']])
ws2.append(['契合度封顶', CFG['契合度标定']['封顶']])
for k, v in CFG['获取难度'].items():
    ws2.append([f'获取难度:{k}', f'{v[0]} / 权重{v[1]}'])

ws3 = wb.create_sheet('供给需求')
ws3.append(['单位', '供给', '需求'])
for u in sorted(set(list(CFG['单位供给']) + list(CFG['单位需求']))):
    ws3.append([u,
                '、'.join(f'{k}{v}' for k, v in CFG['单位供给'].get(u, {}).items()),
                '、'.join(f'{k}{v}' for k, v in CFG['单位需求'].get(u, {}).items())])

ws4 = wb.create_sheet('强度榜')
hdr = list(strength_rows[0])
ws4.append(hdr)
for row in strength_rows:
    ws4.append([row[h] for h in hdr])

ws5 = wb.create_sheet('组合前100')
ws5.append(['#', 'A', 'B', '分A', '分B', '契合', '组合分', '类型', '主因'])
for r, k in enumerate(combo_idx, 1):
    i, j = divmod(int(k), G)
    if i > j:
        i, j = j, i
    why = '、'.join(name.split(':')[1] for name, val in top_contrib(i, j, 2) if abs(val) > 0.05)
    ws5.append([r, NAMES[i], NAMES[j], round(float(S[i]), 2), round(float(S[j]), 2),
                round(float(C[i, j]), 2), round(float(V[i, j]), 2), pair_type(i, j), why])

ws6 = wb.create_sheet('每将前10')
ws6.append(['武将', '排名', '搭档', '契合', '组合分', '类型'])
for i in order:
    row_c = C[i].copy()
    row_c[i] = -1e9
    for j in np.argsort(-row_c)[:10]:
        ws6.append([NAMES[i], int(rank[i]), NAMES[j], round(float(C[i, j]), 2),
                    round(float(V[i, j]), 2), pair_type(i, j)])

ws7 = wb.create_sheet('选将模拟')
ws7.append(['策略', '期望组合分', '刷新收益'])
for st in STRATS:
    ws7.append([STRAT_NAME[st], round(float(res[st].mean()), 3),
                round(float(res[st].mean() - res_noref[st].mean()), 3)])
ws7.append([])
ws7.append(['交叉胜率', '对方', ''])
for a in STRATS:
    ws7.append([STRAT_NAME[a]] + [win[f'{a}vs{b}'] for b in STRATS])

for sheet in wb.worksheets:
    for col in range(1, sheet.max_column + 1):
        width = 12
        for cell in sheet.iter_cols(min_col=col, max_col=col, max_row=min(sheet.max_row, 200)):
            for c in cell:
                if c.value is not None:
                    width = max(width, min(28, len(str(c.value)) * 1.6))
        sheet.column_dimensions[get_column_letter(col)].width = width
wb.save(REPORT / f'2v2组合评分{SUF}.xlsx')
log('xlsx -> 2v2组合评分.xlsx')

# ---------------------------------------------------------------- 热图
try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DengXian']
    plt.rcParams['axes.unicode_minus'] = False
    top = order[:60]
    fig, ax = plt.subplots(figsize=(13, 11))
    im = ax.imshow(C[np.ix_(top, top)], cmap='RdBu_r', vmin=-1.2, vmax=1.2)
    ax.set_xticks(range(60))
    ax.set_yticks(range(60))
    ax.set_xticklabels([NAMES[k] for k in top], rotation=90, fontsize=7)
    ax.set_yticklabels([NAMES[k] for k in top], fontsize=7)
    ax.set_title('2v2 契合度矩阵（单走分前 60）')
    fig.colorbar(im, ax=ax, fraction=0.03, label='契合度')
    fig.tight_layout()
    fig.savefig(REPORT / f'2v2_契合热图{SUF}.png', dpi=150)
    plt.close(fig)
    log('热图 -> 2v2_契合热图.png')
except Exception as exc:  # pragma: no cover
    log(f'热图跳过：{exc}')

# ---------------------------------------------------------------- 控制台摘要
log('')
log('单走分前 15：')
for i in order[:15]:
    log(f'  {int(rank[i]):3d}. {NAMES[i]:<8s} 单将{S[i]:6.2f} 单走{solo[i]:6.2f} '
        f'契合波动{row_sd[i]:.2f} 百搭{versatile[i]:.2f} 最佳搭档 {NAMES[best_partner[i]]}({C[i, best_partner[i]]:+.2f})')
log('')
log('组合前 10：')
for k in combo_idx[:10]:
    i, j = divmod(int(k), G)
    if i > j:
        i, j = j, i
    log(f'  {NAMES[i]} + {NAMES[j]}  {V[i, j]:.2f}  契合{C[i, j]:+.2f}  {pair_type(i, j)}')
log('')
types = {}
for i in range(G):
    for j in range(i + 1, G):
        t = pair_type(i, j)
        types[t] = types.get(t, 0) + 1
log('组合类型分布：' + '，'.join(f'{k} {v}' for k, v in sorted(types.items(), key=lambda x: -x[1])))
log('')
Csorted = sorted(((C[i, j], i, j) for i in range(G) for j in range(i + 1, G)), reverse=True)[:12]
log('契合度前 12（纯协同，不看强度）：')
for c, i, j in Csorted:
    why = '、'.join(f'{name.split(":")[1]}' for name, val in top_contrib(i, j, 2) if abs(val) > 0.05)
    log(f'  {NAMES[i]} + {NAMES[j]}  契合{c:+.2f}  {why}')
log('')
log('选将策略期望：' + json.dumps(summary['策略期望组合分'], ensure_ascii=False))
log('交叉胜率：' + json.dumps(summary['交叉胜率'], ensure_ascii=False))
