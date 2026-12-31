# -*- coding: utf-8 -*-
"""用真实自博弈对局校验“联动分”是否有预测力（纯算法，不训练神经网络）。

做法：
  每局记录 4 个武将和获胜队伍（P1/P4 vs P2/P3）。
  特征 = 两队组合的差值：Δ单将分、Δ各联动通道、ΔAOE 误伤。
  拟合逻辑回归 P(一队胜) = σ(b0 + b_s·Δs + Σ b_c·Δf_c)，
  用 5 折交叉验证比较“只用强度”和“强度+联动”的 AUC。

输出：
  控制台摘要 + 输出报告/联动校验.md
  若联动确实提升预测力，写出 规则资产/联动权重.json（供 选将引擎.py 使用）

用法：
  python -X utf8 脚本/校验联动.py
  python -X utf8 脚本/校验联动.py --save     # 确认有效后写权重文件
"""
from __future__ import annotations

import glob
import importlib.util
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '输出报告'
ASSET = ROOT / '规则资产'


def load_engine():
    spec = importlib.util.spec_from_file_location('xj', ROOT / '脚本' / '选将引擎.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


E = load_engine()
CH = E.CH_NAMES
K = len(CH)


# ------------------------------------------------------------------ 数据
def load_games(idx):
    cache = ROOT / '临时文件' / '_games_cache.json'
    if cache.exists():
        raw = json.loads(cache.read_text(encoding='utf-8'))
        return [(r['names'], r['win']) for r in raw
                if all(n in idx for n in r['names'])]
    rows = []
    files = [f for f in glob.glob(str(REPORT / '**' / '*.jsonl'), recursive=True)
             if Path(f).stat().st_size > 0]
    for f in files:
        try:
            with open(f, encoding='utf-8') as fh:
                for line in fh:
                    line = line.strip()
                    if not line or '"winner_team"' not in line:
                        continue
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    names = r.get('names') or []
                    if len(names) != 4 or r.get('winner_team') not in (0, 1):
                        continue
                    if any(n not in idx for n in names):
                        continue
                    if any(str(n).startswith('训练/') for n in names):
                        continue
                    rows.append((names, int(r['winner_team'])))
        except Exception:
            continue
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps([dict(names=n, win=w) for n, w in rows],
                                    ensure_ascii=False), encoding='utf-8')
    except Exception:
        pass
    return rows


def feats(P, names):
    a, d = P['idx'][names[0]], P['idx'][names[3]]   # P1/P4 = 队0
    b, c = P['idx'][names[1]], P['idx'][names[2]]   # P2/P3 = 队1
    s0 = P['s'][a] + P['s'][d]
    s1 = P['s'][b] + P['s'][c]
    f0, p0 = E.channel_values(P, a, d)
    f1, p1 = E.channel_values(P, b, c)
    f = [f0[k] - f1[k] for k in range(K)]
    return s0 - s1, f, p0 - p1


# ------------------------------------------------------------------ 逻辑回归
def sigmoid(x):
    if x > 35:
        return 1.0
    if x < -35:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


def solve(A, b):
    n = len(A)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            continue
        M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= pv
        for r in range(n):
            if r != col and abs(M[r][col]) > 1e-15:
                fac = M[r][col]
                for j in range(col, n + 1):
                    M[r][j] -= fac * M[col][j]
    return [M[i][n] for i in range(n)]


def fit_logit(X, y, lam=1.0, iters=60):
    n, k = len(X), len(X[0])
    beta = [0.0] * k
    for _ in range(iters):
        grad = [0.0] * k
        H = [[0.0] * k for _ in range(k)]
        for i in range(n):
            eta = sum(beta[j] * X[i][j] for j in range(k))
            p = sigmoid(eta)
            w = max(p * (1 - p), 1e-6)
            for j in range(k):
                grad[j] += X[i][j] * (y[i] - p)
                for m in range(k):
                    H[j][m] += w * X[i][j] * X[i][m]
        for j in range(1, k):
            grad[j] -= lam * beta[j]
            H[j][j] += lam
        H[0][0] += 1e-6
        try:
            delta = solve(H, grad)
        except Exception:
            break
        beta = [beta[j] + delta[j] for j in range(k)]
        if max(abs(d) for d in delta) < 1e-7:
            break
    # 标准误：H^-1 对角
    se = [0.0] * k
    try:
        H = [[0.0] * k for _ in range(k)]
        for i in range(n):
            eta = sum(beta[j] * X[i][j] for j in range(k))
            p = sigmoid(eta)
            w = max(p * (1 - p), 1e-6)
            for j in range(k):
                for m in range(k):
                    H[j][m] += w * X[i][j] * X[i][m]
        for j in range(1, k):
            H[j][j] += lam
        H[0][0] += 1e-6
        for j in range(k):
            e = [0.0] * k
            e[j] = 1.0
            coef = solve(H, e)
            se[j] = math.sqrt(max(coef[j], 1e-9))
    except Exception:
        pass
    return beta, se


def auc(scores, y):
    pairs = sorted(zip(scores, y))
    # rank sum
    ranks = [0.0] * len(pairs)
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        r = (i + j) / 2.0 + 1
        for t in range(i, j + 1):
            ranks[t] = r
        i = j + 1
    n1 = sum(1 for _, t in pairs if t == 1)
    n0 = len(pairs) - n1
    if n1 == 0 or n0 == 0:
        return 0.5
    s1 = sum(r for r, (_, t) in zip(ranks, pairs) if t == 1)
    return (s1 - n1 * (n1 + 1) / 2.0) / (n1 * n0)


def cv_auc(X, y, cols, folds=5, lam=1.0):
    n = len(X)
    idx = list(range(n))
    random.Random(7).shuffle(idx)
    fold_of = {g: g % folds for g in idx}
    pred = [0.0] * n
    for f in range(folds):
        tr = [i for i in idx if fold_of[i] != f]
        te = [i for i in idx if fold_of[i] == f]
        Xtr = [[1.0] + [X[i][c] for c in cols] for i in tr]
        ytr = [y[i] for i in tr]
        beta, _ = fit_logit(Xtr, ytr, lam)
        for i in te:
            pred[i] = sigmoid(sum(beta[j] * ([1.0] + [X[i][c] for c in cols])[j]
                                  for j in range(len(beta))))
    return auc(pred, y)


def main():
    save = '--save' in sys.argv
    P = E.build()
    rows = load_games(P['idx'])
    print(f'可用对局：{len(rows)}（四将全部在 353 池内，排除白板）')
    if len(rows) < 100:
        print('样本不足，退出')
        return 2

    X, y = [], []
    for names, win in rows:
        ds, f, pa = feats(P, names)
        X.append([ds] + f + [pa])
        y.append(win)
    KF = K + 1
    print(f'队0（P1/P4）胜率：{sum(y) / len(y):.3f}')

    # 只用强度
    a_s = cv_auc(X, y, [0])
    # 强度 + 联动
    a_all = cv_auc(X, y, list(range(1, KF + 1)))
    # 只用联动（规则权重），以及扣掉强度后的联动残差
    w0 = list(E.RULE_W) + [-0.5]
    syn = [sum(w0[k] * row[1 + k] for k in range(KF)) for row in X]
    a_syn = auc(syn, y)
    # 联动对强度做线性残差
    ds = [row[0] for row in X]
    mx, my = sum(ds) / len(ds), sum(syn) / len(syn)
    cov = sum((ds[i] - mx) * (syn[i] - my) for i in range(len(ds)))
    var = sum((v - mx) ** 2 for v in ds) or 1e-9
    slope = cov / var
    resid = [syn[i] - slope * (ds[i] - mx) for i in range(len(ds))]
    a_res = auc(resid, y)
    # 强度接近的局面（|Δs|≤3）里，联动是否还能分开胜负
    close = [i for i in range(len(X)) if abs(ds[i]) <= 3.0]
    a_close = auc([syn[i] for i in close], [y[i] for i in close]) if len(close) > 50 else float('nan')

    print(f'AUC：只用强度 {a_s:.4f} | 只用联动 {a_syn:.4f} | 联动扣掉强度后 {a_res:.4f} | 强度+联动 {a_all:.4f}')
    print(f'强度接近的局面（|Δs|≤3）：{len(close)} 局，联动 AUC {a_close:.4f}')
    # 全量拟合
    beta, se = fit_logit([[1.0] + row for row in X], y, lam=1.0)

    print(f'AUC：只用强度 {a_s:.4f} → 强度+联动 {a_all:.4f}（提升 {a_all - a_s:+.4f}）')
    print()
    print('系数（logit/单位）：')
    print(f"  Δ单将分   {beta[0]:+7.3f}  se={se[0]:.3f}")
    lines = ['# 联动校验：用真实对局检验“机制联动”是否有预测力', '',
             f'- 对局数：{len(rows)}（标包自博弈，四将均在 353 池）',
             f'- 队0（P1/P4）胜率：{sum(y) / len(y):.3f}',
             f'- AUC：只用强度 **{a_s:.4f}**｜只用联动 **{a_syn:.4f}**｜联动扣强度残差 **{a_res:.4f}**｜强度+联动 **{a_all:.4f}**',
             f'- 强度接近（|Δs|≤3）的 {len(close)} 局里，联动 AUC **{a_close:.4f}**',
             '', '> AUC 0.5 = 随机。强度接近时才是联动真正要起作用的地方；那里的 AUC 才决定联动值不值钱。',
             '', '| 通道 | 系数 | 标准误 | z | 规则初值 |', '|---|---:|---:|---:|---:|']
    for j, name in enumerate(CH):
        b, s = beta[1 + j], se[1 + j]
        z = b / s if s > 0 else 0.0
        rule = dict(zip(CH, E.RULE_W))[name]
        lines.append(f'| {name} | {b:+.3f} | {s:.3f} | {z:+.2f} | {rule:+.2f} |')
        print(f'  {name:<8s}{b:+7.3f}  se={s:.3f}  z={z:+.2f}')
    b, s = beta[-1], se[-1]
    lines.append(f'| AOE误伤 | {b:+.3f} | {s:.3f} | {b / s if s else 0:+.2f} | -0.50 |')
    print(f'  AOE误伤  {b:+7.3f}  se={s:.3f}')

    verdict = ('联动在强度接近时有区分力，可用于选将' if a_close > 0.55
               else '联动暂未提供强度之外的预测力，权重不应凌驾强度')
    if a_s < 0.55:
        verdict += f'；注意强度本身也只有 AUC {a_s:.3f}，说明这批自博弈对局不足以检验选将优劣'
    print()
    print('结论：' + verdict)
    lines += ['', f'**结论**：{verdict}', '']
    (REPORT / '联动校验.md').write_text('\n'.join(lines), encoding='utf-8')
    print('报告 -> 输出报告/联动校验.md')

    if save:
        w = {name: round(beta[1 + j], 4) for j, name in enumerate(CH)}
        E.write_json_atomic(ASSET / '联动权重.json', dict(
            source=f'对局回归 n={len(rows)} auc {a_s:.3f}->{a_all:.3f}',
            scale=E.SCALE, weights=w,
            note='由 校验联动.py 拟合；改回规则权重只需删除本文件。'))
        print('权重 -> 规则资产/联动权重.json')
    return 0


if __name__ == '__main__':
    sys.exit(main())